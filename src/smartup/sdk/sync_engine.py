"""Reusable multi-tenant synchronization engine with InMemory, SQLite, and PostgreSQL adapters."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from smartup.sdk.client import SmartUpClient
from smartup.sdk.config import OrganizationContext
from smartup.sdk.errors import ConfigurationError, OrganizationScopeError
from smartup.sdk.normalization import normalize_decimal

POSTGRES_DDL = """
CREATE TABLE IF NOT EXISTS sync_checkpoints (
    tenant_id TEXT NOT NULL,
    filial_id TEXT NOT NULL,
    stream_name TEXT NOT NULL,
    next_cursor TEXT NOT NULL,
    extraction_completed BOOLEAN NOT NULL DEFAULT FALSE,
    sync_generation INTEGER NOT NULL DEFAULT 1,
    authorized_filials_digest TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, filial_id, stream_name)
);

CREATE TABLE IF NOT EXISTS source_manifest (
    tenant_id TEXT NOT NULL,
    filial_id TEXT NOT NULL,
    stream_name TEXT NOT NULL,
    sync_generation INTEGER NOT NULL,
    row_filial_id TEXT NOT NULL,
    deal_id TEXT NOT NULL,
    total_amount NUMERIC(18, 4) NOT NULL,
    PRIMARY KEY (tenant_id, filial_id, stream_name, sync_generation, row_filial_id, deal_id)
);

CREATE TABLE IF NOT EXISTS raw_staging (
    id BIGSERIAL PRIMARY KEY,
    run_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    filial_id TEXT NOT NULL,
    stream_name TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    payload JSONB NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (run_id, tenant_id, filial_id, stream_name, entity_id)
);

CREATE TABLE IF NOT EXISTS fact_orders (
    tenant_id TEXT NOT NULL,
    filial_id TEXT NOT NULL,
    deal_id TEXT NOT NULL,
    external_id TEXT,
    deal_time TEXT,
    status TEXT,
    total_amount NUMERIC(18, 4) NOT NULL,
    PRIMARY KEY (tenant_id, filial_id, deal_id)
);
""".strip()

POSTGRES_UPSERT_ORDER_SQL = """
INSERT INTO fact_orders (
    tenant_id, filial_id, deal_id, external_id, deal_time, status, total_amount
)
VALUES (
    %(tenant_id)s, %(filial_id)s, %(deal_id)s, %(external_id)s,
    %(deal_time)s, %(status)s, %(total_amount)s
)
ON CONFLICT (tenant_id, filial_id, deal_id) DO UPDATE SET
    external_id = EXCLUDED.external_id,
    deal_time = EXCLUDED.deal_time,
    status = EXCLUDED.status,
    total_amount = EXCLUDED.total_amount;
""".strip()


@dataclass(frozen=True)
class SyncCheckpoint:
    """Persisted checkpoint metadata scoped by tenant, filial, and stream."""

    tenant_id: str
    filial_id: str
    stream_name: str
    next_cursor: str
    extraction_completed: bool
    sync_generation: int
    authorized_filials_digest: str
    window_bookmark: str = ""


@dataclass(frozen=True)
class SyncReconciliationReport:
    """Exact record-set and Decimal reconciliation verdict without self-referential shortcuts."""

    reconciled: bool
    mode: str
    verification_status: str
    sync_generation: int
    extraction_completed: bool
    checkpoint_consistent: bool
    scope_consistent: bool
    missing_ids: tuple[str, ...]
    excess_ids: tuple[str, ...]
    duplicate_source_ids: tuple[str, ...]
    mismatched_values: tuple[str, ...]
    expected_total_amount: Decimal
    actual_total_amount: Decimal
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class SyncRunOutcome:
    """Structured summary produced by SynchronizationEngine."""

    tenant_id: str
    requested_filial_id: str
    stream_name: str
    operation_id: str
    sync_generation: int
    run_outcome: str
    pages_fetched: int
    rows_staged: int
    rows_published: int
    final_cursor: str
    extraction_completed: bool
    storage_backend: str
    reconciliation: SyncReconciliationReport


@runtime_checkable
class SyncStorageAdapter(Protocol):
    """Storage backend contract for atomic staging, manifests, checkpoints, and publication."""

    backend_name: str

    def init_schema(self) -> None:
        ...

    def load_checkpoint(
        self, *, tenant_id: str, filial_id: str, stream_name: str
    ) -> SyncCheckpoint | None:
        ...

    def load_manifest(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        sync_generation: int,
    ) -> dict[tuple[str, str], Decimal]:
        ...

    def load_target_records(
        self, *, tenant_id: str, filial_id: str, strict_single_branch: bool
    ) -> dict[tuple[str, str], Decimal]:
        ...

    def begin_new_full_generation(
        self, *, tenant_id: str, filial_id: str, strict_single_branch: bool
    ) -> None:
        ...

    def seed_incremental_manifest(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        sync_generation: int,
        baseline: Mapping[tuple[str, str], Decimal],
    ) -> None:
        ...

    def commit_page(
        self,
        *,
        run_id: str,
        tenant_id: str,
        checkpoint_filial_id: str,
        stream_name: str,
        sync_generation: int,
        scope_digest: str,
        next_cursor: str,
        extraction_completed: bool,
        window_bookmark: str,
        rows: Sequence[Mapping[str, Any]],
        entity_id_key: str,
        amount_key: str,
        simulate_failure_after_stage: bool = False,
    ) -> int:
        ...


def compute_scope_digest(org: OrganizationContext) -> str:
    """Compute canonical digest of authorized branch permissions for scope-change detection."""
    raw = (
        f"strict={org.strict_single_branch}|"
        f"{','.join(sorted(org.allowed_filial_ids))}"
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


class InMemorySyncStorage:
    """Thread-safe in-memory SyncStorageAdapter for deterministic fast unit testing."""

    backend_name = "in_memory"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.checkpoints: dict[tuple[str, str, str], SyncCheckpoint] = {}
        self.manifests: dict[tuple[str, str, str, int], dict[tuple[str, str], Decimal]] = {}
        self.staging: list[dict[str, Any]] = []
        self.facts: dict[tuple[str, str, str], dict[str, Any]] = {}

    def init_schema(self) -> None:
        return None

    def load_checkpoint(
        self, *, tenant_id: str, filial_id: str, stream_name: str
    ) -> SyncCheckpoint | None:
        with self._lock:
            return self.checkpoints.get((tenant_id, filial_id, stream_name))

    def load_manifest(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        sync_generation: int,
    ) -> dict[tuple[str, str], Decimal]:
        with self._lock:
            return dict(
                self.manifests.get((tenant_id, filial_id, stream_name, sync_generation), {})
            )

    def load_target_records(
        self, *, tenant_id: str, filial_id: str, strict_single_branch: bool
    ) -> dict[tuple[str, str], Decimal]:
        with self._lock:
            out: dict[tuple[str, str], Decimal] = {}
            for (tid, r_fid, eid), rec in self.facts.items():
                if tid != tenant_id:
                    continue
                if strict_single_branch and r_fid != filial_id:
                    continue
                out[(r_fid, eid)] = Decimal(str(rec["amount"]))
            return out

    def begin_new_full_generation(
        self, *, tenant_id: str, filial_id: str, strict_single_branch: bool
    ) -> None:
        with self._lock:
            to_del = [
                k
                for k in self.facts
                if k[0] == tenant_id and (not strict_single_branch or k[1] == filial_id)
            ]
            for k in to_del:
                del self.facts[k]

    def seed_incremental_manifest(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        sync_generation: int,
        baseline: Mapping[tuple[str, str], Decimal],
    ) -> None:
        with self._lock:
            self.manifests[(tenant_id, filial_id, stream_name, sync_generation)] = dict(baseline)

    def commit_page(
        self,
        *,
        run_id: str,
        tenant_id: str,
        checkpoint_filial_id: str,
        stream_name: str,
        sync_generation: int,
        scope_digest: str,
        next_cursor: str,
        extraction_completed: bool,
        window_bookmark: str,
        rows: Sequence[Mapping[str, Any]],
        entity_id_key: str,
        amount_key: str,
        simulate_failure_after_stage: bool = False,
    ) -> int:
        with self._lock:
            staged_snapshot = list(self.staging)
            manifest_key = (tenant_id, checkpoint_filial_id, stream_name, sync_generation)
            manifest_copy = dict(self.manifests.get(manifest_key, {}))
            facts_copy = dict(self.facts)
            staged_count = 0
            try:
                for row in rows:
                    row_fid = str(row.get("filial_id") or checkpoint_filial_id)
                    eid = str(row[entity_id_key])
                    amt = normalize_decimal(
                        row.get(amount_key, "0"),
                        field_name=amount_key,
                        allow_null=False,
                        allow_empty=False,
                    )
                    assert amt is not None
                    staged_snapshot.append(
                        {
                            "run_id": run_id,
                            "tenant_id": tenant_id,
                            "filial_id": row_fid,
                            "stream_name": stream_name,
                            "entity_id": eid,
                            "payload": dict(row),
                        }
                    )
                    staged_count += 1
                    if simulate_failure_after_stage:
                        raise RuntimeError("Simulated mid-transaction failure after stage")
                    manifest_copy[(row_fid, eid)] = amt
                    facts_copy[(tenant_id, row_fid, eid)] = {
                        "external_id": str(row.get("external_id", "")),
                        "deal_time": str(row.get("deal_time", "")),
                        "status": str(row.get("status", "")),
                        "amount": amt,
                    }
                self.staging = staged_snapshot
                self.manifests[manifest_key] = manifest_copy
                self.facts = facts_copy
                self.checkpoints[(tenant_id, checkpoint_filial_id, stream_name)] = SyncCheckpoint(
                    tenant_id=tenant_id,
                    filial_id=checkpoint_filial_id,
                    stream_name=stream_name,
                    next_cursor=next_cursor,
                    extraction_completed=extraction_completed,
                    sync_generation=sync_generation,
                    authorized_filials_digest=scope_digest,
                    window_bookmark=window_bookmark,
                )
            except Exception:
                raise
            return staged_count


class SqliteSyncStorage:
    """SQLite SyncStorageAdapter mirroring canonical PostgreSQL transactional layout."""

    backend_name = "sqlite"

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0, isolation_level=None)
        conn.execute("PRAGMA busy_timeout = 10000")
        return conn

    def init_schema(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sync_checkpoints (
                    tenant_id TEXT NOT NULL,
                    filial_id TEXT NOT NULL,
                    stream_name TEXT NOT NULL,
                    next_cursor TEXT NOT NULL,
                    extraction_completed INTEGER NOT NULL DEFAULT 0,
                    sync_generation INTEGER NOT NULL DEFAULT 1,
                    authorized_filials_digest TEXT NOT NULL DEFAULT '',
                    window_bookmark TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (tenant_id, filial_id, stream_name)
                );
                CREATE TABLE IF NOT EXISTS source_manifest (
                    tenant_id TEXT NOT NULL,
                    filial_id TEXT NOT NULL,
                    stream_name TEXT NOT NULL,
                    sync_generation INTEGER NOT NULL,
                    row_filial_id TEXT NOT NULL,
                    deal_id TEXT NOT NULL,
                    total_amount TEXT NOT NULL,
                    PRIMARY KEY (
                        tenant_id, filial_id, stream_name,
                        sync_generation, row_filial_id, deal_id
                    )
                );
                CREATE TABLE IF NOT EXISTS raw_staging (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    tenant_id TEXT NOT NULL,
                    filial_id TEXT NOT NULL,
                    stream_name TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS fact_orders (
                    tenant_id TEXT NOT NULL,
                    filial_id TEXT NOT NULL,
                    deal_id TEXT NOT NULL,
                    external_id TEXT,
                    deal_time TEXT,
                    status TEXT,
                    total_amount TEXT NOT NULL,
                    PRIMARY KEY (tenant_id, filial_id, deal_id)
                );
                """
            )
        finally:
            conn.close()

    def load_checkpoint(
        self, *, tenant_id: str, filial_id: str, stream_name: str
    ) -> SyncCheckpoint | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT next_cursor, extraction_completed, sync_generation, "
                "authorized_filials_digest, window_bookmark "
                "FROM sync_checkpoints WHERE tenant_id = ? AND filial_id = ? AND stream_name = ?",
                (tenant_id, filial_id, stream_name),
            ).fetchone()
            if not row:
                return None
            return SyncCheckpoint(
                tenant_id=tenant_id,
                filial_id=filial_id,
                stream_name=stream_name,
                next_cursor=str(row[0]),
                extraction_completed=bool(row[1]),
                sync_generation=int(row[2]),
                authorized_filials_digest=str(row[3]),
                window_bookmark=str(row[4]),
            )
        finally:
            conn.close()

    def load_manifest(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        sync_generation: int,
    ) -> dict[tuple[str, str], Decimal]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT row_filial_id, deal_id, total_amount FROM source_manifest "
                "WHERE tenant_id = ? AND filial_id = ? AND stream_name = ? AND sync_generation = ?",
                (tenant_id, filial_id, stream_name, sync_generation),
            ).fetchall()
            return {(str(r[0]), str(r[1])): Decimal(str(r[2])) for r in rows}
        finally:
            conn.close()

    def load_target_records(
        self, *, tenant_id: str, filial_id: str, strict_single_branch: bool
    ) -> dict[tuple[str, str], Decimal]:
        conn = self._connect()
        try:
            if strict_single_branch:
                rows = conn.execute(
                    "SELECT filial_id, deal_id, total_amount FROM fact_orders "
                    "WHERE tenant_id = ? AND filial_id = ?",
                    (tenant_id, filial_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT filial_id, deal_id, total_amount FROM fact_orders WHERE tenant_id = ?",
                    (tenant_id,),
                ).fetchall()
            return {(str(r[0]), str(r[1])): Decimal(str(r[2])) for r in rows}
        finally:
            conn.close()

    def begin_new_full_generation(
        self, *, tenant_id: str, filial_id: str, strict_single_branch: bool
    ) -> None:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            if strict_single_branch:
                conn.execute(
                    "DELETE FROM fact_orders WHERE tenant_id = ? AND filial_id = ?",
                    (tenant_id, filial_id),
                )
            else:
                conn.execute("DELETE FROM fact_orders WHERE tenant_id = ?", (tenant_id,))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def seed_incremental_manifest(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        sync_generation: int,
        baseline: Mapping[tuple[str, str], Decimal],
    ) -> None:
        if not baseline:
            return
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.executemany(
                "INSERT OR REPLACE INTO source_manifest"
                "(tenant_id, filial_id, stream_name, sync_generation, "
                "row_filial_id, deal_id, total_amount) VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        tenant_id,
                        filial_id,
                        stream_name,
                        sync_generation,
                        rf,
                        did,
                        format(val, "f"),
                    )
                    for (rf, did), val in baseline.items()
                ],
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def commit_page(
        self,
        *,
        run_id: str,
        tenant_id: str,
        checkpoint_filial_id: str,
        stream_name: str,
        sync_generation: int,
        scope_digest: str,
        next_cursor: str,
        extraction_completed: bool,
        window_bookmark: str,
        rows: Sequence[Mapping[str, Any]],
        entity_id_key: str,
        amount_key: str,
        simulate_failure_after_stage: bool = False,
    ) -> int:
        conn = self._connect()
        staged_count = 0
        try:
            conn.execute("BEGIN IMMEDIATE")
            for row in rows:
                row_fid = str(row.get("filial_id") or checkpoint_filial_id)
                eid = str(row[entity_id_key])
                amt = normalize_decimal(
                    row.get(amount_key, "0"),
                    field_name=amount_key,
                    allow_null=False,
                    allow_empty=False,
                )
                assert amt is not None
                conn.execute(
                    "INSERT INTO raw_staging"
                    "(run_id, tenant_id, filial_id, stream_name, entity_id, payload) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        run_id,
                        tenant_id,
                        row_fid,
                        stream_name,
                        eid,
                        json.dumps(dict(row), default=str),
                    ),
                )
                staged_count += 1
                if simulate_failure_after_stage:
                    raise RuntimeError("Simulated mid-transaction failure before publication")

                conn.execute(
                    "INSERT INTO source_manifest("
                    "tenant_id, filial_id, stream_name, sync_generation, "
                    "row_filial_id, deal_id, total_amount) VALUES (?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(tenant_id, filial_id, stream_name, "
                    "sync_generation, row_filial_id, deal_id) DO UPDATE SET "
                    "total_amount = excluded.total_amount",
                    (
                        tenant_id,
                        checkpoint_filial_id,
                        stream_name,
                        sync_generation,
                        row_fid,
                        eid,
                        format(amt, "f"),
                    ),
                )
                conn.execute(
                    "INSERT INTO fact_orders("
                    "tenant_id, filial_id, deal_id, external_id, deal_time, status, total_amount"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(tenant_id, filial_id, deal_id) DO UPDATE SET "
                    "external_id = excluded.external_id, deal_time = excluded.deal_time, "
                    "status = excluded.status, total_amount = excluded.total_amount",
                    (
                        tenant_id,
                        row_fid,
                        eid,
                        str(row.get("external_id", "")),
                        str(row.get("deal_time", "")),
                        str(row.get("status", "")),
                        format(amt, "f"),
                    ),
                )

            conn.execute(
                "INSERT INTO sync_checkpoints("
                "tenant_id, filial_id, stream_name, next_cursor, extraction_completed, "
                "sync_generation, authorized_filials_digest, window_bookmark) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(tenant_id, filial_id, stream_name) DO UPDATE SET "
                "next_cursor = excluded.next_cursor, "
                "extraction_completed = excluded.extraction_completed, "
                "sync_generation = excluded.sync_generation, "
                "authorized_filials_digest = excluded.authorized_filials_digest, "
                "window_bookmark = excluded.window_bookmark",
                (
                    tenant_id,
                    checkpoint_filial_id,
                    stream_name,
                    next_cursor,
                    1 if extraction_completed else 0,
                    sync_generation,
                    scope_digest,
                    window_bookmark,
                ),
            )
            conn.commit()
            return staged_count
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


class PostgresSyncStorage:
    """Real PostgreSQL SyncStorageAdapter using psycopg when optional extra is installed."""

    backend_name = "postgresql"
    DDL = POSTGRES_DDL
    UPSERT_ORDER_SQL = POSTGRES_UPSERT_ORDER_SQL

    def __init__(self, dsn: str) -> None:
        self.dsn = dsn
        try:
            import psycopg  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ConfigurationError(
                "PostgresSyncStorage requires 'psycopg' "
                "(install extra: smartup-api-skill[postgres])"
            ) from exc
        self._psycopg = psycopg
        self.init_schema()

    def _connect(self) -> Any:
        return self._psycopg.connect(self.dsn)

    def init_schema(self) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(self.DDL)
                cur.execute(
                    "ALTER TABLE sync_checkpoints "
                    "ADD COLUMN IF NOT EXISTS window_bookmark TEXT NOT NULL DEFAULT ''"
                )
            conn.commit()

    def load_checkpoint(
        self, *, tenant_id: str, filial_id: str, stream_name: str
    ) -> SyncCheckpoint | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT next_cursor, extraction_completed, sync_generation, "
                "authorized_filials_digest, window_bookmark "
                "FROM sync_checkpoints "
                "WHERE tenant_id = %s AND filial_id = %s AND stream_name = %s",
                (tenant_id, filial_id, stream_name),
            )
            row = cur.fetchone()
            if not row:
                return None
            return SyncCheckpoint(
                tenant_id=tenant_id,
                filial_id=filial_id,
                stream_name=stream_name,
                next_cursor=str(row[0]),
                extraction_completed=bool(row[1]),
                sync_generation=int(row[2]),
                authorized_filials_digest=str(row[3]),
                window_bookmark=str(row[4]),
            )

    def load_manifest(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        sync_generation: int,
    ) -> dict[tuple[str, str], Decimal]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT row_filial_id, deal_id, total_amount FROM source_manifest "
                "WHERE tenant_id = %s AND filial_id = %s "
                "AND stream_name = %s AND sync_generation = %s",
                (tenant_id, filial_id, stream_name, sync_generation),
            )
            return {(str(r[0]), str(r[1])): Decimal(str(r[2])) for r in cur.fetchall()}

    def load_target_records(
        self, *, tenant_id: str, filial_id: str, strict_single_branch: bool
    ) -> dict[tuple[str, str], Decimal]:
        with self._connect() as conn, conn.cursor() as cur:
            if strict_single_branch:
                cur.execute(
                    "SELECT filial_id, deal_id, total_amount FROM fact_orders "
                    "WHERE tenant_id = %s AND filial_id = %s",
                    (tenant_id, filial_id),
                )
            else:
                cur.execute(
                    "SELECT filial_id, deal_id, total_amount FROM fact_orders WHERE tenant_id = %s",
                    (tenant_id,),
                )
            return {(str(r[0]), str(r[1])): Decimal(str(r[2])) for r in cur.fetchall()}

    def begin_new_full_generation(
        self, *, tenant_id: str, filial_id: str, strict_single_branch: bool
    ) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                if strict_single_branch:
                    cur.execute(
                        "DELETE FROM fact_orders WHERE tenant_id = %s AND filial_id = %s",
                        (tenant_id, filial_id),
                    )
                else:
                    cur.execute(
                        "DELETE FROM fact_orders WHERE tenant_id = %s", (tenant_id,)
                    )
            conn.commit()

    def seed_incremental_manifest(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        sync_generation: int,
        baseline: Mapping[tuple[str, str], Decimal],
    ) -> None:
        if not baseline:
            return
        with self._connect() as conn:
            with conn.cursor() as cur:
                for (rf, did), val in baseline.items():
                    cur.execute(
                        "INSERT INTO source_manifest("
                        "tenant_id, filial_id, stream_name, sync_generation, "
                        "row_filial_id, deal_id, total_amount) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                        "ON CONFLICT(tenant_id, filial_id, stream_name, "
                        "sync_generation, row_filial_id, deal_id) DO UPDATE SET "
                        "total_amount = EXCLUDED.total_amount",
                        (tenant_id, filial_id, stream_name, sync_generation, rf, did, val),
                    )
            conn.commit()

    def commit_page(
        self,
        *,
        run_id: str,
        tenant_id: str,
        checkpoint_filial_id: str,
        stream_name: str,
        sync_generation: int,
        scope_digest: str,
        next_cursor: str,
        extraction_completed: bool,
        window_bookmark: str,
        rows: Sequence[Mapping[str, Any]],
        entity_id_key: str,
        amount_key: str,
        simulate_failure_after_stage: bool = False,
    ) -> int:
        staged_count = 0
        with self._connect() as conn:
            try:
                with conn.cursor() as cur:
                    for row in rows:
                        row_fid = str(row.get("filial_id") or checkpoint_filial_id)
                        eid = str(row[entity_id_key])
                        amt = normalize_decimal(
                            row.get(amount_key, "0"),
                            field_name=amount_key,
                            allow_null=False,
                            allow_empty=False,
                        )
                        assert amt is not None
                        cur.execute(
                            "INSERT INTO raw_staging("
                            "run_id, tenant_id, filial_id, stream_name, entity_id, payload) "
                            "VALUES (%s, %s, %s, %s, %s, %s::jsonb) "
                            "ON CONFLICT(run_id, tenant_id, filial_id, stream_name, entity_id) "
                            "DO UPDATE SET payload = EXCLUDED.payload",
                            (
                                run_id,
                                tenant_id,
                                row_fid,
                                stream_name,
                                eid,
                                json.dumps(dict(row), default=str),
                            ),
                        )
                        staged_count += 1
                        if simulate_failure_after_stage:
                            raise RuntimeError(
                                "Simulated mid-transaction failure before publication"
                            )
                        cur.execute(
                            "INSERT INTO source_manifest("
                            "tenant_id, filial_id, stream_name, sync_generation, "
                            "row_filial_id, deal_id, total_amount) "
                            "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                            "ON CONFLICT(tenant_id, filial_id, stream_name, "
                            "sync_generation, row_filial_id, deal_id) DO UPDATE SET "
                            "total_amount = EXCLUDED.total_amount",
                            (
                                tenant_id,
                                checkpoint_filial_id,
                                stream_name,
                                sync_generation,
                                row_fid,
                                eid,
                                amt,
                            ),
                        )
                        cur.execute(
                            self.UPSERT_ORDER_SQL,
                            {
                                "tenant_id": tenant_id,
                                "filial_id": row_fid,
                                "deal_id": eid,
                                "external_id": str(row.get("external_id", "")),
                                "deal_time": str(row.get("deal_time", "")),
                                "status": str(row.get("status", "")),
                                "total_amount": amt,
                            },
                        )
                    cur.execute(
                        "INSERT INTO sync_checkpoints("
                        "tenant_id, filial_id, stream_name, next_cursor, extraction_completed, "
                        "sync_generation, authorized_filials_digest, window_bookmark) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                        "ON CONFLICT(tenant_id, filial_id, stream_name) DO UPDATE SET "
                        "next_cursor = EXCLUDED.next_cursor, "
                        "extraction_completed = EXCLUDED.extraction_completed, "
                        "sync_generation = EXCLUDED.sync_generation, "
                        "authorized_filials_digest = EXCLUDED.authorized_filials_digest, "
                        "window_bookmark = EXCLUDED.window_bookmark",
                        (
                            tenant_id,
                            checkpoint_filial_id,
                            stream_name,
                            next_cursor,
                            extraction_completed,
                            sync_generation,
                            scope_digest,
                            window_bookmark,
                        ),
                    )
                conn.commit()
                return staged_count
            except Exception:
                conn.rollback()
                raise


@dataclass
class SynchronizationEngine:
    """Reusable synchronization coordinator combining SDK client & SyncStorageAdapter."""

    client: SmartUpClient
    storage: SyncStorageAdapter
    _locks: dict[tuple[str, str, str], threading.Lock] = field(default_factory=dict, init=False)
    _locks_guard: threading.Lock = field(default_factory=threading.Lock, init=False)

    def _stream_lock(self, tenant_id: str, filial_id: str, stream_name: str) -> threading.Lock:
        k = (tenant_id, filial_id, stream_name)
        with self._locks_guard:
            if k not in self._locks:
                self._locks[k] = threading.Lock()
            return self._locks[k]

    def sync_stream(
        self,
        operation_id: str,
        *,
        stream_name: str | None = None,
        payload: dict[str, Any] | None = None,
        snapshot_mode: Literal["full", "incremental"] = "full",
        entity_id_key: str = "deal_id",
        amount_key: str = "total_amount",
        run_id: str = "sync-run-1",
        max_pages: int = 20,
        page_size: int | None = 50,
        start_new_generation: bool = False,
        window_bookmark: str = "",
        simulate_failure_after_stage: bool = False,
    ) -> SyncRunOutcome:
        """Execute transactional extraction, manifest, publication, and exact reconciliation."""
        org = self.client.config.organization
        s_name = stream_name or operation_id
        scope_digest = compute_scope_digest(org)

        lock = self._stream_lock(org.tenant_id, org.filial_id, s_name)
        with lock:
            cp = self.storage.load_checkpoint(
                tenant_id=org.tenant_id, filial_id=org.filial_id, stream_name=s_name
            )
            prior_cursor = cp.next_cursor if cp else "0"
            prior_completed = cp.extraction_completed if cp else False
            prior_gen = cp.sync_generation if cp else 1
            prior_manifest = self.storage.load_manifest(
                tenant_id=org.tenant_id,
                filial_id=org.filial_id,
                stream_name=s_name,
                sync_generation=prior_gen,
            )

            # Completed checkpoint without new generation verifies target against persisted manifest
            if prior_cursor == "-1" and not start_new_generation:
                report = self.reconcile(
                    stream_name=s_name,
                    expected_records=prior_manifest,
                    duplicate_source_ids=(),
                    extraction_completed=prior_completed,
                    mode=snapshot_mode,
                    expected_cursor="-1",
                    sync_generation=prior_gen,
                    is_no_op_resume=True,
                )
                return SyncRunOutcome(
                    tenant_id=org.tenant_id,
                    requested_filial_id=org.filial_id,
                    stream_name=s_name,
                    operation_id=operation_id,
                    sync_generation=prior_gen,
                    run_outcome=(
                        "no_op_resume" if report.reconciled else report.verification_status
                    ),
                    pages_fetched=0,
                    rows_staged=0,
                    rows_published=len(prior_manifest),
                    final_cursor="-1",
                    extraction_completed=prior_completed,
                    storage_backend=self.storage.backend_name,
                    reconciliation=report,
                )

            if start_new_generation and cp is not None:
                active_gen = prior_gen + 1
                start_cursor = "0"
                prior_baseline = prior_manifest if snapshot_mode == "incremental" else {}
            else:
                active_gen = prior_gen
                start_cursor = "0" if prior_cursor == "-1" else prior_cursor
                prior_baseline = prior_manifest

            res = self.client.execute_read(
                operation_id,
                payload=payload if payload is not None else {},
                max_pages=max_pages,
                page_size=page_size,
                start_cursor=start_cursor,
            )

            # Check row-level org ownership explicitly before staging/publication
            for raw_r in res.raw_rows:
                r_fid = str(raw_r.get("filial_id") or org.filial_id)
                if r_fid not in org.allowed_filial_ids:
                    raise OrganizationScopeError(
                        "Returned row filial_id outside authorized OrganizationContext",
                        operation_id=operation_id,
                    )
                if org.strict_single_branch and r_fid != org.filial_id:
                    raise OrganizationScopeError(
                        "Sibling filial_id rejected under strict_single_branch sync policy",
                        operation_id=operation_id,
                    )

            if start_new_generation:
                if snapshot_mode == "full":
                    self.storage.begin_new_full_generation(
                        tenant_id=org.tenant_id,
                        filial_id=org.filial_id,
                        strict_single_branch=org.strict_single_branch,
                    )
                elif prior_baseline:
                    self.storage.seed_incremental_manifest(
                        tenant_id=org.tenant_id,
                        filial_id=org.filial_id,
                        stream_name=s_name,
                        sync_generation=active_gen,
                        baseline=prior_baseline,
                    )

            final_cursor = (
                "-1"
                if res.completed
                else (res.pagination.next_cursor or res.pagination.last_cursor or "0")
            )
            staged_count = self.storage.commit_page(
                run_id=run_id,
                tenant_id=org.tenant_id,
                checkpoint_filial_id=org.filial_id,
                stream_name=s_name,
                sync_generation=active_gen,
                scope_digest=scope_digest,
                next_cursor=final_cursor,
                extraction_completed=res.completed,
                window_bookmark=window_bookmark,
                rows=res.raw_rows,
                entity_id_key=entity_id_key,
                amount_key=amount_key,
                simulate_failure_after_stage=simulate_failure_after_stage,
            )

            source_records: dict[tuple[str, str], Decimal] = {}
            for raw_r in res.raw_rows:
                rf = str(raw_r.get("filial_id") or org.filial_id)
                eid = str(raw_r[entity_id_key])
                amt = normalize_decimal(
                    raw_r.get(amount_key, "0"),
                    field_name=amount_key,
                    allow_null=False,
                    allow_empty=False,
                )
                assert amt is not None
                source_records[(rf, eid)] = amt

            expected = (
                source_records
                if snapshot_mode == "full"
                else {**prior_baseline, **source_records}
            )
            report = self.reconcile(
                stream_name=s_name,
                expected_records=expected,
                duplicate_source_ids=res.pagination.duplicate_row_keys,
                extraction_completed=res.completed,
                mode=snapshot_mode,
                expected_cursor=final_cursor,
                sync_generation=active_gen,
                is_no_op_resume=False,
            )
            outcome = "newly_verified" if report.reconciled else report.verification_status
            return SyncRunOutcome(
                tenant_id=org.tenant_id,
                requested_filial_id=org.filial_id,
                stream_name=s_name,
                operation_id=operation_id,
                sync_generation=active_gen,
                run_outcome=outcome,
                pages_fetched=res.pagination.pages_fetched,
                rows_staged=staged_count,
                rows_published=len(source_records),
                final_cursor=final_cursor,
                extraction_completed=res.completed,
                storage_backend=self.storage.backend_name,
                reconciliation=report,
            )

    def reconcile(
        self,
        *,
        stream_name: str,
        expected_records: Mapping[tuple[str, str], Decimal],
        duplicate_source_ids: tuple[str, ...],
        extraction_completed: bool,
        mode: str,
        expected_cursor: str,
        sync_generation: int,
        is_no_op_resume: bool,
    ) -> SyncReconciliationReport:
        org = self.client.config.organization
        expected_scope_digest = compute_scope_digest(org)
        target = self.storage.load_target_records(
            tenant_id=org.tenant_id,
            filial_id=org.filial_id,
            strict_single_branch=org.strict_single_branch,
        )
        cp = self.storage.load_checkpoint(
            tenant_id=org.tenant_id, filial_id=org.filial_id, stream_name=stream_name
        )

        missing = tuple(
            f"{fid}:{eid}" for fid, eid in sorted(set(expected_records) - set(target))
        )
        excess = tuple(
            f"{fid}:{eid}" for fid, eid in sorted(set(target) - set(expected_records))
        )
        mismatched = tuple(
            f"{fid}:{eid}"
            for (fid, eid) in sorted(set(expected_records) & set(target))
            if expected_records[(fid, eid)] != target[(fid, eid)]
        )
        exp_total = sum(expected_records.values(), Decimal("0"))
        act_total = sum(target.values(), Decimal("0"))
        checkpoint_ok = bool(
            cp is not None
            and cp.next_cursor == expected_cursor
            and cp.sync_generation == sync_generation
            and (not is_no_op_resume or cp.extraction_completed)
        )
        scope_ok = bool(cp is not None and cp.authorized_filials_digest == expected_scope_digest)

        reasons: list[str] = []
        if not extraction_completed:
            reasons.append("incomplete_extraction")
        if missing:
            reasons.append("missing_target_records")
        if excess:
            reasons.append("excess_target_records")
        if duplicate_source_ids:
            reasons.append("duplicate_source_records")
        if mismatched:
            reasons.append("decimal_value_mismatch")
        if exp_total != act_total:
            reasons.append("decimal_total_mismatch")
        if not checkpoint_ok:
            reasons.append("checkpoint_inconsistent")
        if not scope_ok:
            reasons.append("authorized_scope_mismatch")

        reconciled = len(reasons) == 0
        if reconciled:
            v_status = (
                "previously_completed_verified" if is_no_op_resume else "newly_verified"
            )
        elif not scope_ok:
            v_status = "scope_changed"
        elif not extraction_completed:
            v_status = "incomplete_extraction"
        elif is_no_op_resume:
            v_status = "stale_or_corrupted_target"
        else:
            v_status = "reconciliation_failed"

        return SyncReconciliationReport(
            reconciled=reconciled,
            mode=mode,
            verification_status=v_status,
            sync_generation=sync_generation,
            extraction_completed=extraction_completed,
            checkpoint_consistent=checkpoint_ok,
            scope_consistent=scope_ok,
            missing_ids=missing,
            excess_ids=excess,
            duplicate_source_ids=duplicate_source_ids,
            mismatched_values=mismatched,
            expected_total_amount=exp_total,
            actual_total_amount=act_total,
            reasons=tuple(reasons),
        )
