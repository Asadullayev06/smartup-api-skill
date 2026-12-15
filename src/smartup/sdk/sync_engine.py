"""Atomic generation-based synchronization engine with InMemory, SQLite, & PostgreSQL."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
import uuid
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from smartup.read_verifier import OrgScopeModel, classify_org_scope_model
from smartup.sdk.client import SmartUpClient
from smartup.sdk.config import OrganizationContext
from smartup.sdk.errors import (
    ConfigurationError,
    OrganizationScopeError,
    PaginationError,
)
from smartup.sdk.normalization import normalize_decimal
from smartup.sdk.pagination import (
    ContinuationState,
    compute_request_filter_hash,
)

SYNC_SCHEMA_VERSION = 2

POSTGRES_DDL = """
CREATE TABLE IF NOT EXISTS sync_schema_migrations (
    version INTEGER PRIMARY KEY,
    description TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS sync_checkpoints (
    tenant_id TEXT NOT NULL,
    filial_id TEXT NOT NULL,
    stream_name TEXT NOT NULL,
    next_cursor TEXT NOT NULL,
    extraction_completed BOOLEAN NOT NULL DEFAULT FALSE,
    sync_generation INTEGER NOT NULL DEFAULT 1,
    authorized_filials_digest TEXT NOT NULL DEFAULT '',
    window_bookmark TEXT NOT NULL DEFAULT '',
    operation_id TEXT NOT NULL DEFAULT '',
    filter_hash TEXT NOT NULL DEFAULT '',
    contract_hash TEXT NOT NULL DEFAULT '',
    strict_single_branch BOOLEAN NOT NULL DEFAULT TRUE,
    continuation_json TEXT NOT NULL DEFAULT '',
    published BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, filial_id, stream_name)
);

CREATE TABLE IF NOT EXISTS sync_generations (
    tenant_id TEXT NOT NULL,
    filial_id TEXT NOT NULL,
    stream_name TEXT NOT NULL,
    sync_generation INTEGER NOT NULL,
    operation_id TEXT NOT NULL,
    snapshot_mode TEXT NOT NULL,
    filter_hash TEXT NOT NULL,
    contract_hash TEXT NOT NULL,
    authorized_filials_digest TEXT NOT NULL,
    strict_single_branch BOOLEAN NOT NULL DEFAULT TRUE,
    status TEXT NOT NULL DEFAULT 'staging',
    pages_fetched INTEGER NOT NULL DEFAULT 0,
    rows_staged INTEGER NOT NULL DEFAULT 0,
    extraction_completed BOOLEAN NOT NULL DEFAULT FALSE,
    duplicate_keys_json TEXT NOT NULL DEFAULT '[]',
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    published_at TIMESTAMPTZ,
    PRIMARY KEY (tenant_id, filial_id, stream_name, sync_generation)
);

CREATE TABLE IF NOT EXISTS sync_active_generations (
    tenant_id TEXT NOT NULL,
    filial_id TEXT NOT NULL,
    stream_name TEXT NOT NULL,
    active_generation INTEGER NOT NULL,
    published_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (tenant_id, filial_id, stream_name)
);

CREATE TABLE IF NOT EXISTS staged_orders (
    tenant_id TEXT NOT NULL,
    checkpoint_filial_id TEXT NOT NULL,
    stream_name TEXT NOT NULL,
    sync_generation INTEGER NOT NULL,
    row_filial_id TEXT NOT NULL,
    deal_id TEXT NOT NULL,
    external_id TEXT,
    deal_time TEXT,
    status TEXT,
    total_amount NUMERIC(18, 4) NOT NULL,
    PRIMARY KEY (
        tenant_id, checkpoint_filial_id, stream_name, sync_generation, row_filial_id, deal_id
    )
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
    sync_generation INTEGER NOT NULL DEFAULT 1,
    entity_id TEXT NOT NULL,
    payload JSONB NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (run_id, tenant_id, filial_id, stream_name, entity_id)
);

CREATE TABLE IF NOT EXISTS fact_orders (
    tenant_id TEXT NOT NULL,
    stream_name TEXT NOT NULL DEFAULT 'v2_order_list',
    filial_id TEXT NOT NULL,
    deal_id TEXT NOT NULL,
    external_id TEXT,
    deal_time TEXT,
    status TEXT,
    total_amount NUMERIC(18, 4) NOT NULL,
    sync_generation INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (tenant_id, stream_name, filial_id, deal_id)
);

CREATE INDEX IF NOT EXISTS idx_fact_orders_scope
    ON fact_orders (tenant_id, stream_name, filial_id);
CREATE INDEX IF NOT EXISTS idx_staged_orders_gen
    ON staged_orders (tenant_id, checkpoint_filial_id, stream_name, sync_generation);
""".strip()

POSTGRES_UPSERT_ORDER_SQL = """
INSERT INTO fact_orders (
    tenant_id, stream_name, filial_id, deal_id,
    external_id, deal_time, status, total_amount, sync_generation
)
VALUES (
    %(tenant_id)s, %(stream_name)s, %(filial_id)s, %(deal_id)s, %(external_id)s,
    %(deal_time)s, %(status)s, %(total_amount)s, %(sync_generation)s
)
ON CONFLICT (tenant_id, stream_name, filial_id, deal_id) DO UPDATE SET
    external_id = EXCLUDED.external_id,
    deal_time = EXCLUDED.deal_time,
    status = EXCLUDED.status,
    total_amount = EXCLUDED.total_amount,
    sync_generation = EXCLUDED.sync_generation;
""".strip()


@dataclass(frozen=True)
class SyncCheckpoint:
    """Persisted checkpoint metadata bound to tenant, filial, stream, filter, & contract."""

    tenant_id: str
    filial_id: str
    stream_name: str
    next_cursor: str
    extraction_completed: bool
    sync_generation: int
    authorized_filials_digest: str
    window_bookmark: str = ""
    operation_id: str = ""
    filter_hash: str = ""
    contract_hash: str = ""
    strict_single_branch: bool = True
    continuation_json: str = ""
    published: bool = False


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
    active_published_generation: int | None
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
    """Storage contract for lock-coordinated staging, manifests, & atomic publication."""

    backend_name: str

    def init_schema(self) -> None:
        ...

    def schema_version(self) -> int:
        ...

    @contextmanager
    def acquire_stream_lock(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        timeout_seconds: float = 10.0,
    ) -> Iterator[None]:
        ...

    def load_checkpoint(
        self, *, tenant_id: str, filial_id: str, stream_name: str
    ) -> SyncCheckpoint | None:
        ...

    def load_active_generation(
        self, *, tenant_id: str, filial_id: str, stream_name: str
    ) -> int | None:
        ...

    def next_generation_number(
        self, *, tenant_id: str, filial_id: str, stream_name: str
    ) -> int:
        ...

    def begin_generation(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        sync_generation: int,
        operation_id: str,
        snapshot_mode: str,
        filter_hash: str,
        contract_hash: str,
        scope_digest: str,
        strict_single_branch: bool,
    ) -> None:
        ...

    def mark_generation_status(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        sync_generation: int,
        status: str,
    ) -> None:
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

    def load_staged_records(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        sync_generation: int,
    ) -> dict[tuple[str, str], Decimal]:
        ...

    def load_generation_duplicates(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        sync_generation: int,
    ) -> tuple[str, ...]:
        ...

    def load_target_records(
        self,
        *,
        tenant_id: str,
        stream_name: str,
        authorized_filial_ids: frozenset[str],
    ) -> dict[tuple[str, str], Decimal]:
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

    def stage_page(
        self,
        *,
        run_id: str,
        tenant_id: str,
        checkpoint_filial_id: str,
        stream_name: str,
        sync_generation: int,
        operation_id: str,
        filter_hash: str,
        contract_hash: str,
        scope_digest: str,
        strict_single_branch: bool,
        next_cursor: str,
        extraction_completed: bool,
        window_bookmark: str,
        continuation_json: str,
        rows: Sequence[Mapping[str, Any]],
        entity_id_key: str,
        amount_key: str,
        record_duplicates: bool = True,
        simulate_failure_after_stage: bool = False,
    ) -> int:
        ...

    def publish_generation(
        self,
        *,
        tenant_id: str,
        checkpoint_filial_id: str,
        stream_name: str,
        sync_generation: int,
        snapshot_mode: str,
        authorized_filial_ids: frozenset[str],
        scope_digest: str,
        strict_single_branch: bool,
        operation_id: str,
        filter_hash: str,
        contract_hash: str,
        continuation_json: str,
        retain_generations: int = 2,
        simulate_failure_during_publication: bool = False,
    ) -> int:
        ...


def compute_scope_digest(org: OrganizationContext) -> str:
    """Compute canonical digest of authorized branch permissions & explicit code bindings."""
    code_pairs = ",".join(f"{k}={v}" for k, v in sorted(org.filial_codes_by_id().items()))
    raw = (
        f"strict={org.strict_single_branch}|"
        f"{','.join(sorted(org.allowed_filial_ids))}|"
        f"{code_pairs}"
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _parse_optional_decimal(
    row: Mapping[str, Any], amount_key: str
) -> Decimal:
    amt = normalize_decimal(
        row.get(amount_key, "0"),
        field_name=amount_key,
        allow_null=False,
        allow_empty=False,
    )
    assert amt is not None
    return amt


def _authorized_branches_for_org(org: OrganizationContext) -> frozenset[str]:
    if org.strict_single_branch:
        return frozenset({org.filial_id})
    return org.allowed_filial_ids


class InMemorySyncStorage:
    """Thread-safe in-memory SyncStorageAdapter implementing atomic generation swap."""

    backend_name = "in_memory"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stream_locks: dict[tuple[str, str, str], threading.Lock] = {}
        self.checkpoints: dict[tuple[str, str, str], SyncCheckpoint] = {}
        self.generations: dict[tuple[str, str, str, int], dict[str, Any]] = {}
        self.active_generations: dict[tuple[str, str, str], int] = {}
        self.staged_rows: dict[
            tuple[str, str, str, int], dict[tuple[str, str], dict[str, Any]]
        ] = {}
        self.manifests: dict[tuple[str, str, str, int], dict[tuple[str, str], Decimal]] = {}
        self.gen_duplicates: dict[tuple[str, str, str, int], list[str]] = {}
        self.staging: list[dict[str, Any]] = []
        # Keyed by (tenant_id, stream_name, row_filial_id, entity_id)
        self.facts: dict[tuple[str, str, str, str], dict[str, Any]] = {}

    def init_schema(self) -> None:
        return None

    def schema_version(self) -> int:
        return SYNC_SCHEMA_VERSION

    @contextmanager
    def acquire_stream_lock(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        timeout_seconds: float = 10.0,
    ) -> Iterator[None]:
        k = (tenant_id, filial_id, stream_name)
        with self._lock:
            lk = self._stream_locks.setdefault(k, threading.Lock())
        acquired = lk.acquire(timeout=timeout_seconds)
        if not acquired:
            raise ConfigurationError("Timed out acquiring in-memory stream lock")
        try:
            yield
        finally:
            lk.release()

    def load_checkpoint(
        self, *, tenant_id: str, filial_id: str, stream_name: str
    ) -> SyncCheckpoint | None:
        with self._lock:
            return self.checkpoints.get((tenant_id, filial_id, stream_name))

    def load_active_generation(
        self, *, tenant_id: str, filial_id: str, stream_name: str
    ) -> int | None:
        with self._lock:
            return self.active_generations.get((tenant_id, filial_id, stream_name))

    def next_generation_number(
        self, *, tenant_id: str, filial_id: str, stream_name: str
    ) -> int:
        with self._lock:
            existing = [
                gen
                for (t, f, s, gen) in self.generations
                if t == tenant_id and f == filial_id and s == stream_name
            ]
            active = self.active_generations.get((tenant_id, filial_id, stream_name), 0)
            return max([active, *existing], default=0) + 1

    def begin_generation(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        sync_generation: int,
        operation_id: str,
        snapshot_mode: str,
        filter_hash: str,
        contract_hash: str,
        scope_digest: str,
        strict_single_branch: bool,
    ) -> None:
        with self._lock:
            key = (tenant_id, filial_id, stream_name, sync_generation)
            if key not in self.generations:
                self.generations[key] = {
                    "operation_id": operation_id,
                    "snapshot_mode": snapshot_mode,
                    "filter_hash": filter_hash,
                    "contract_hash": contract_hash,
                    "authorized_filials_digest": scope_digest,
                    "strict_single_branch": strict_single_branch,
                    "status": "staging",
                    "pages_fetched": 0,
                    "rows_staged": 0,
                    "extraction_completed": False,
                }
                self.staged_rows.setdefault(key, {})
                self.manifests.setdefault(key, {})
                self.gen_duplicates.setdefault(key, [])

    def mark_generation_status(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        sync_generation: int,
        status: str,
    ) -> None:
        with self._lock:
            key = (tenant_id, filial_id, stream_name, sync_generation)
            if key in self.generations:
                self.generations[key]["status"] = status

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

    def load_staged_records(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        sync_generation: int,
    ) -> dict[tuple[str, str], Decimal]:
        with self._lock:
            rows = self.staged_rows.get((tenant_id, filial_id, stream_name, sync_generation), {})
            return {k: Decimal(str(v["amount"])) for k, v in rows.items()}

    def load_generation_duplicates(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        sync_generation: int,
    ) -> tuple[str, ...]:
        with self._lock:
            gen_key = (tenant_id, filial_id, stream_name, sync_generation)
            return tuple(self.gen_duplicates.get(gen_key, [])[:50])

    def load_target_records(
        self,
        *,
        tenant_id: str,
        stream_name: str,
        authorized_filial_ids: frozenset[str],
    ) -> dict[tuple[str, str], Decimal]:
        with self._lock:
            out: dict[tuple[str, str], Decimal] = {}
            for (tid, sname, r_fid, eid), rec in self.facts.items():
                if tid != tenant_id or sname != stream_name:
                    continue
                if r_fid not in authorized_filial_ids:
                    continue
                out[(r_fid, eid)] = Decimal(str(rec["amount"]))
            return out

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
            key = (tenant_id, filial_id, stream_name, sync_generation)
            cur = self.manifests.setdefault(key, {})
            for k, v in baseline.items():
                cur.setdefault(k, v)

    def stage_page(
        self,
        *,
        run_id: str,
        tenant_id: str,
        checkpoint_filial_id: str,
        stream_name: str,
        sync_generation: int,
        operation_id: str,
        filter_hash: str,
        contract_hash: str,
        scope_digest: str,
        strict_single_branch: bool,
        next_cursor: str,
        extraction_completed: bool,
        window_bookmark: str,
        continuation_json: str,
        rows: Sequence[Mapping[str, Any]],
        entity_id_key: str,
        amount_key: str,
        record_duplicates: bool = True,
        simulate_failure_after_stage: bool = False,
    ) -> int:
        with self._lock:
            gen_key = (tenant_id, checkpoint_filial_id, stream_name, sync_generation)
            staged_snapshot = list(self.staging)
            manifest_copy = dict(self.manifests.get(gen_key, {}))
            staged_rows_copy = dict(self.staged_rows.get(gen_key, {}))
            dups_copy = list(self.gen_duplicates.get(gen_key, []))
            staged_count = 0

            for row in rows:
                row_fid = str(row.get("filial_id") or checkpoint_filial_id)
                eid = str(row[entity_id_key])
                amt = _parse_optional_decimal(row, amount_key)
                staged_snapshot.append(
                    {
                        "run_id": run_id,
                        "tenant_id": tenant_id,
                        "filial_id": row_fid,
                        "stream_name": stream_name,
                        "sync_generation": sync_generation,
                        "entity_id": eid,
                        "payload": dict(row),
                    }
                )
                staged_count += 1
                if simulate_failure_after_stage:
                    raise RuntimeError("Simulated mid-transaction failure after stage")
                if record_duplicates and (row_fid, eid) in staged_rows_copy:
                    dups_copy.append(f"{row_fid}:{eid}")
                manifest_copy[(row_fid, eid)] = amt
                staged_rows_copy[(row_fid, eid)] = {
                    "external_id": str(row.get("external_id", "")),
                    "deal_time": str(row.get("deal_time", "")),
                    "status": str(row.get("status", "")),
                    "amount": amt,
                }

            self.staging = staged_snapshot
            self.manifests[gen_key] = manifest_copy
            self.staged_rows[gen_key] = staged_rows_copy
            self.gen_duplicates[gen_key] = dups_copy
            if gen_key in self.generations:
                self.generations[gen_key]["pages_fetched"] += 1
                self.generations[gen_key]["rows_staged"] += staged_count
                self.generations[gen_key]["extraction_completed"] = extraction_completed
                if extraction_completed:
                    self.generations[gen_key]["status"] = "extracted"
            self.checkpoints[(tenant_id, checkpoint_filial_id, stream_name)] = SyncCheckpoint(
                tenant_id=tenant_id,
                filial_id=checkpoint_filial_id,
                stream_name=stream_name,
                next_cursor=next_cursor,
                extraction_completed=extraction_completed,
                sync_generation=sync_generation,
                authorized_filials_digest=scope_digest,
                window_bookmark=window_bookmark,
                operation_id=operation_id,
                filter_hash=filter_hash,
                contract_hash=contract_hash,
                strict_single_branch=strict_single_branch,
                continuation_json=continuation_json,
                published=False,
            )
            return staged_count

    def publish_generation(
        self,
        *,
        tenant_id: str,
        checkpoint_filial_id: str,
        stream_name: str,
        sync_generation: int,
        snapshot_mode: str,
        authorized_filial_ids: frozenset[str],
        scope_digest: str,
        strict_single_branch: bool,
        operation_id: str,
        filter_hash: str,
        contract_hash: str,
        continuation_json: str,
        retain_generations: int = 2,
        simulate_failure_during_publication: bool = False,
    ) -> int:
        with self._lock:
            stream_key = (tenant_id, checkpoint_filial_id, stream_name)
            cur_active = self.active_generations.get(stream_key, 0)
            if cur_active >= sync_generation:
                raise ConfigurationError(
                    f"Generation conflict: active generation {cur_active} >= {sync_generation}"
                )
            gen_key = (tenant_id, checkpoint_filial_id, stream_name, sync_generation)
            staged = self.staged_rows.get(gen_key, {})

            facts_copy = dict(self.facts)
            if snapshot_mode == "full":
                to_del = [
                    k
                    for k in facts_copy
                    if k[0] == tenant_id
                    and k[1] == stream_name
                    and k[2] in authorized_filial_ids
                ]
                for dk in to_del:
                    del facts_copy[dk]

            if simulate_failure_during_publication:
                raise RuntimeError("Simulated mid-publication failure before commit")

            for (row_fid, eid), rec in staged.items():
                if row_fid not in authorized_filial_ids:
                    raise OrganizationScopeError(
                        "Cannot publish row belonging to unauthorized filial_id",
                        operation_id=operation_id,
                    )
                facts_copy[(tenant_id, stream_name, row_fid, eid)] = {
                    **rec,
                    "sync_generation": sync_generation,
                }

            self.facts = facts_copy
            self.active_generations[stream_key] = sync_generation
            for gk, meta in self.generations.items():
                if gk[:3] == stream_key and meta.get("status") == "published":
                    meta["status"] = "superseded"
            if gen_key in self.generations:
                self.generations[gen_key]["status"] = "published"

            prev_cp = self.checkpoints.get(stream_key)
            self.checkpoints[stream_key] = SyncCheckpoint(
                tenant_id=tenant_id,
                filial_id=checkpoint_filial_id,
                stream_name=stream_name,
                next_cursor="-1",
                extraction_completed=True,
                sync_generation=sync_generation,
                authorized_filials_digest=scope_digest,
                window_bookmark=prev_cp.window_bookmark if prev_cp else "",
                operation_id=operation_id,
                filter_hash=filter_hash,
                contract_hash=contract_hash,
                strict_single_branch=strict_single_branch,
                continuation_json=continuation_json,
                published=True,
            )

            # Safe retention cleanup (preserve active + last retain_generations)
            min_keep = sync_generation - max(1, retain_generations) + 1
            for old_gen in list(self.staged_rows):
                if (
                    old_gen[:3] == stream_key
                    and old_gen[3] < min_keep
                    and old_gen[3] != sync_generation
                ):
                    self.staged_rows.pop(old_gen, None)
                    self.manifests.pop(old_gen, None)
                    self.gen_duplicates.pop(old_gen, None)
            return len(staged)


class SqliteSyncStorage:
    """SQLite SyncStorageAdapter with durable leases, schema migrations, & atomic publication."""

    backend_name = "sqlite"

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._thread_lock = threading.Lock()
        self._stream_locks: dict[tuple[str, str, str], threading.Lock] = {}
        self.init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15.0, isolation_level=None)
        conn.execute("PRAGMA busy_timeout = 15000")
        return conn

    def schema_version(self) -> int:
        conn = self._connect()
        try:
            exists = conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name='sync_schema_migrations'"
            ).fetchone()
            if not exists:
                old_tbl = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='fact_orders'"
                ).fetchone()
                return 1 if old_tbl else 0
            row = conn.execute(
                "SELECT COALESCE(MAX(version), 0) FROM sync_schema_migrations"
            ).fetchone()
            return int(row[0]) if row else 0
        finally:
            conn.close()

    def init_schema(self) -> None:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            has_mig = conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name='sync_schema_migrations'"
            ).fetchone()
            if has_mig:
                row = conn.execute(
                    "SELECT COALESCE(MAX(version), 0) FROM sync_schema_migrations"
                ).fetchone()
                ver = int(row[0]) if row else 0
                if ver > SYNC_SCHEMA_VERSION:
                    raise ConfigurationError(
                        f"Database schema version {ver} is newer than "
                        f"supported v{SYNC_SCHEMA_VERSION}"
                    )

            # Check if upgrading from Phase 2 v1 schema (fact_orders without stream_name)
            fact_cols = {
                r[1]
                for r in conn.execute("PRAGMA table_info(fact_orders)").fetchall()
            }
            if fact_cols and "stream_name" not in fact_cols:
                cp_rows = conn.execute(
                    "SELECT tenant_id, filial_id, stream_name, sync_generation, "
                    "extraction_completed FROM sync_checkpoints"
                ).fetchall()
                inferred_stream: dict[tuple[str, str], tuple[str, int]] = {}
                ambiguous: set[tuple[str, str]] = set()
                for tid, fid, sname, sgen, _ in cp_rows:
                    key = (str(tid), str(fid))
                    if key in inferred_stream and inferred_stream[key][0] != str(sname):
                        ambiguous.add(key)
                    else:
                        inferred_stream[key] = (str(sname), int(sgen))

                v1_rows = conn.execute(
                    "SELECT tenant_id, filial_id, deal_id, external_id, deal_time, "
                    "status, total_amount FROM fact_orders"
                ).fetchall()
                conn.execute("ALTER TABLE fact_orders RENAME TO fact_orders_v1_migrating")
                conn.execute(
                    """
                    CREATE TABLE fact_orders (
                        tenant_id TEXT NOT NULL,
                        stream_name TEXT NOT NULL DEFAULT 'v2_order_list',
                        filial_id TEXT NOT NULL,
                        deal_id TEXT NOT NULL,
                        external_id TEXT,
                        deal_time TEXT,
                        status TEXT,
                        total_amount TEXT NOT NULL,
                        sync_generation INTEGER NOT NULL DEFAULT 1,
                        PRIMARY KEY (tenant_id, stream_name, filial_id, deal_id)
                    )
                    """
                )
                for tid, fid, did, eid, dtime, st, amt in v1_rows:
                    key = (str(tid), str(fid))
                    if key not in ambiguous and key in inferred_stream:
                        sname, sgen = inferred_stream[key]
                    else:
                        sname, sgen = "v2_order_list", 1
                    conn.execute(
                        "INSERT INTO fact_orders("
                        "tenant_id, stream_name, filial_id, deal_id, "
                        "external_id, deal_time, status, total_amount, sync_generation"
                        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (tid, sname, fid, did, eid, dtime, st, amt, sgen),
                    )
                migrated_cnt = int(conn.execute("SELECT COUNT(*) FROM fact_orders").fetchone()[0])
                if migrated_cnt != len(v1_rows):
                    raise ConfigurationError(
                        "SQLite v1->v2 fact_orders row count verification failed"
                    )
                conn.execute("DROP TABLE fact_orders_v1_migrating")

            # Add any missing v2 columns on sync_checkpoints or raw_staging
            cp_cols = {
                r[1]
                for r in conn.execute("PRAGMA table_info(sync_checkpoints)").fetchall()
            }
            if cp_cols:
                for col_name, col_def in (
                    ("window_bookmark", "TEXT NOT NULL DEFAULT ''"),
                    ("operation_id", "TEXT NOT NULL DEFAULT ''"),
                    ("filter_hash", "TEXT NOT NULL DEFAULT ''"),
                    ("contract_hash", "TEXT NOT NULL DEFAULT ''"),
                    ("strict_single_branch", "INTEGER NOT NULL DEFAULT 1"),
                    ("continuation_json", "TEXT NOT NULL DEFAULT ''"),
                    ("published", "INTEGER NOT NULL DEFAULT 0"),
                ):
                    if col_name not in cp_cols:
                        conn.execute(
                            f"ALTER TABLE sync_checkpoints ADD COLUMN {col_name} {col_def}"
                        )

            raw_cols = {
                r[1]
                for r in conn.execute("PRAGMA table_info(raw_staging)").fetchall()
            }
            if raw_cols and "sync_generation" not in raw_cols:
                conn.execute(
                    "ALTER TABLE raw_staging ADD COLUMN sync_generation INTEGER NOT NULL DEFAULT 1"
                )

            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sync_schema_migrations (
                    version INTEGER PRIMARY KEY,
                    description TEXT NOT NULL,
                    applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS sync_checkpoints (
                    tenant_id TEXT NOT NULL,
                    filial_id TEXT NOT NULL,
                    stream_name TEXT NOT NULL,
                    next_cursor TEXT NOT NULL,
                    extraction_completed INTEGER NOT NULL DEFAULT 0,
                    sync_generation INTEGER NOT NULL DEFAULT 1,
                    authorized_filials_digest TEXT NOT NULL DEFAULT '',
                    window_bookmark TEXT NOT NULL DEFAULT '',
                    operation_id TEXT NOT NULL DEFAULT '',
                    filter_hash TEXT NOT NULL DEFAULT '',
                    contract_hash TEXT NOT NULL DEFAULT '',
                    strict_single_branch INTEGER NOT NULL DEFAULT 1,
                    continuation_json TEXT NOT NULL DEFAULT '',
                    published INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (tenant_id, filial_id, stream_name)
                );
                CREATE TABLE IF NOT EXISTS sync_generations (
                    tenant_id TEXT NOT NULL,
                    filial_id TEXT NOT NULL,
                    stream_name TEXT NOT NULL,
                    sync_generation INTEGER NOT NULL,
                    operation_id TEXT NOT NULL,
                    snapshot_mode TEXT NOT NULL,
                    filter_hash TEXT NOT NULL,
                    contract_hash TEXT NOT NULL,
                    authorized_filials_digest TEXT NOT NULL,
                    strict_single_branch INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'staging',
                    pages_fetched INTEGER NOT NULL DEFAULT 0,
                    rows_staged INTEGER NOT NULL DEFAULT 0,
                    extraction_completed INTEGER NOT NULL DEFAULT 0,
                    duplicate_keys_json TEXT NOT NULL DEFAULT '[]',
                    PRIMARY KEY (tenant_id, filial_id, stream_name, sync_generation)
                );
                CREATE TABLE IF NOT EXISTS sync_active_generations (
                    tenant_id TEXT NOT NULL,
                    filial_id TEXT NOT NULL,
                    stream_name TEXT NOT NULL,
                    active_generation INTEGER NOT NULL,
                    PRIMARY KEY (tenant_id, filial_id, stream_name)
                );
                CREATE TABLE IF NOT EXISTS staged_orders (
                    tenant_id TEXT NOT NULL,
                    checkpoint_filial_id TEXT NOT NULL,
                    stream_name TEXT NOT NULL,
                    sync_generation INTEGER NOT NULL,
                    row_filial_id TEXT NOT NULL,
                    deal_id TEXT NOT NULL,
                    external_id TEXT,
                    deal_time TEXT,
                    status TEXT,
                    total_amount TEXT NOT NULL,
                    PRIMARY KEY (
                        tenant_id, checkpoint_filial_id, stream_name,
                        sync_generation, row_filial_id, deal_id
                    )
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
                    sync_generation INTEGER NOT NULL DEFAULT 1,
                    entity_id TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS fact_orders (
                    tenant_id TEXT NOT NULL,
                    stream_name TEXT NOT NULL DEFAULT 'v2_order_list',
                    filial_id TEXT NOT NULL,
                    deal_id TEXT NOT NULL,
                    external_id TEXT,
                    deal_time TEXT,
                    status TEXT,
                    total_amount TEXT NOT NULL,
                    sync_generation INTEGER NOT NULL DEFAULT 1,
                    PRIMARY KEY (tenant_id, stream_name, filial_id, deal_id)
                );
                CREATE TABLE IF NOT EXISTS sync_leases (
                    lock_key TEXT PRIMARY KEY,
                    holder_id TEXT NOT NULL,
                    acquired_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_sqlite_fact_scope
                    ON fact_orders (tenant_id, stream_name, filial_id);
                CREATE INDEX IF NOT EXISTS idx_sqlite_staged_gen
                    ON staged_orders (
                        tenant_id, checkpoint_filial_id, stream_name, sync_generation
                    );
                """
            )
            # Backfill sync_active_generations for migrated completed checkpoints
            conn.execute(
                """
                INSERT OR IGNORE INTO sync_active_generations(
                    tenant_id, filial_id, stream_name, active_generation
                )
                SELECT tenant_id, filial_id, stream_name, sync_generation
                FROM sync_checkpoints
                WHERE extraction_completed = 1 AND next_cursor = '-1'
                """
            )
            conn.execute(
                "INSERT OR IGNORE INTO sync_schema_migrations(version, description) VALUES (?, ?)",
                (SYNC_SCHEMA_VERSION, "Atomic staged generations, stream-scoped facts, & leases"),
            )
            conn.commit()
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()

    @contextmanager
    def acquire_stream_lock(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        timeout_seconds: float = 10.0,
    ) -> Iterator[None]:
        key = (tenant_id, filial_id, stream_name)
        with self._thread_lock:
            t_lock = self._stream_locks.setdefault(key, threading.Lock())
        if not t_lock.acquire(timeout=timeout_seconds):
            raise ConfigurationError("Timed out waiting for process thread stream lock")
        lock_key = f"{tenant_id}|{filial_id}|{stream_name}"
        holder_id = uuid.uuid4().hex
        deadline = time.monotonic() + timeout_seconds
        try:
            while True:
                conn = self._connect()
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    now = time.time()
                    conn.execute("DELETE FROM sync_leases WHERE acquired_at < ?", (now - 300.0,))
                    cur = conn.execute(
                        "INSERT OR IGNORE INTO sync_leases(lock_key, holder_id, acquired_at) "
                        "VALUES (?, ?, ?)",
                        (lock_key, holder_id, now),
                    )
                    conn.commit()
                    if cur.rowcount == 1:
                        break
                except Exception:
                    if conn.in_transaction:
                        conn.rollback()
                    raise
                finally:
                    conn.close()
                if time.monotonic() >= deadline:
                    raise ConfigurationError(
                        "Timed out acquiring durable SQLite stream lease (concurrent run active)"
                    )
                time.sleep(0.02)
            try:
                yield
            finally:
                conn_rel = self._connect()
                try:
                    conn_rel.execute("BEGIN IMMEDIATE")
                    conn_rel.execute(
                        "DELETE FROM sync_leases WHERE lock_key = ? AND holder_id = ?",
                        (lock_key, holder_id),
                    )
                    conn_rel.commit()
                finally:
                    conn_rel.close()
        finally:
            t_lock.release()

    def load_checkpoint(
        self, *, tenant_id: str, filial_id: str, stream_name: str
    ) -> SyncCheckpoint | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT next_cursor, extraction_completed, sync_generation, "
                "authorized_filials_digest, window_bookmark, operation_id, filter_hash, "
                "contract_hash, strict_single_branch, continuation_json, published "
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
                operation_id=str(row[5]),
                filter_hash=str(row[6]),
                contract_hash=str(row[7]),
                strict_single_branch=bool(row[8]),
                continuation_json=str(row[9]),
                published=bool(row[10]),
            )
        finally:
            conn.close()

    def load_active_generation(
        self, *, tenant_id: str, filial_id: str, stream_name: str
    ) -> int | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT active_generation FROM sync_active_generations "
                "WHERE tenant_id = ? AND filial_id = ? AND stream_name = ?",
                (tenant_id, filial_id, stream_name),
            ).fetchone()
            return int(row[0]) if row else None
        finally:
            conn.close()

    def next_generation_number(
        self, *, tenant_id: str, filial_id: str, stream_name: str
    ) -> int:
        conn = self._connect()
        try:
            r1 = conn.execute(
                "SELECT COALESCE(MAX(sync_generation), 0) FROM sync_generations "
                "WHERE tenant_id = ? AND filial_id = ? AND stream_name = ?",
                (tenant_id, filial_id, stream_name),
            ).fetchone()
            r2 = conn.execute(
                "SELECT COALESCE(MAX(active_generation), 0) FROM sync_active_generations "
                "WHERE tenant_id = ? AND filial_id = ? AND stream_name = ?",
                (tenant_id, filial_id, stream_name),
            ).fetchone()
            return max(int(r1[0]), int(r2[0])) + 1
        finally:
            conn.close()

    def begin_generation(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        sync_generation: int,
        operation_id: str,
        snapshot_mode: str,
        filter_hash: str,
        contract_hash: str,
        scope_digest: str,
        strict_single_branch: bool,
    ) -> None:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT OR IGNORE INTO sync_generations("
                "tenant_id, filial_id, stream_name, sync_generation, operation_id, snapshot_mode, "
                "filter_hash, contract_hash, authorized_filials_digest, strict_single_branch, "
                "status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'staging')",
                (
                    tenant_id,
                    filial_id,
                    stream_name,
                    sync_generation,
                    operation_id,
                    snapshot_mode,
                    filter_hash,
                    contract_hash,
                    scope_digest,
                    1 if strict_single_branch else 0,
                ),
            )
            conn.commit()
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()

    def mark_generation_status(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        sync_generation: int,
        status: str,
    ) -> None:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "UPDATE sync_generations SET status = ? "
                "WHERE tenant_id = ? AND filial_id = ? AND stream_name = ? AND sync_generation = ?",
                (status, tenant_id, filial_id, stream_name, sync_generation),
            )
            conn.commit()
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

    def load_staged_records(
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
                "SELECT row_filial_id, deal_id, total_amount FROM staged_orders "
                "WHERE tenant_id = ? AND checkpoint_filial_id = ? "
                "AND stream_name = ? AND sync_generation = ?",
                (tenant_id, filial_id, stream_name, sync_generation),
            ).fetchall()
            return {(str(r[0]), str(r[1])): Decimal(str(r[2])) for r in rows}
        finally:
            conn.close()

    def load_generation_duplicates(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        sync_generation: int,
    ) -> tuple[str, ...]:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT duplicate_keys_json FROM sync_generations "
                "WHERE tenant_id = ? AND filial_id = ? AND stream_name = ? AND sync_generation = ?",
                (tenant_id, filial_id, stream_name, sync_generation),
            ).fetchone()
            if not row or not row[0]:
                return ()
            data = json.loads(str(row[0]))
            return tuple(str(x) for x in data[:50]) if isinstance(data, list) else ()
        finally:
            conn.close()

    def load_target_records(
        self,
        *,
        tenant_id: str,
        stream_name: str,
        authorized_filial_ids: frozenset[str],
    ) -> dict[tuple[str, str], Decimal]:
        if not authorized_filial_ids:
            return {}
        conn = self._connect()
        try:
            filial_json = json.dumps(sorted(authorized_filial_ids))
            rows = conn.execute(
                "SELECT filial_id, deal_id, total_amount FROM fact_orders "
                "WHERE tenant_id = ? AND stream_name = ? "
                "AND filial_id IN (SELECT value FROM json_each(?))",
                (tenant_id, stream_name, filial_json),
            ).fetchall()
            return {(str(r[0]), str(r[1])): Decimal(str(r[2])) for r in rows}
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
                "INSERT OR IGNORE INTO source_manifest"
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
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()

    def stage_page(
        self,
        *,
        run_id: str,
        tenant_id: str,
        checkpoint_filial_id: str,
        stream_name: str,
        sync_generation: int,
        operation_id: str,
        filter_hash: str,
        contract_hash: str,
        scope_digest: str,
        strict_single_branch: bool,
        next_cursor: str,
        extraction_completed: bool,
        window_bookmark: str,
        continuation_json: str,
        rows: Sequence[Mapping[str, Any]],
        entity_id_key: str,
        amount_key: str,
        record_duplicates: bool = True,
        simulate_failure_after_stage: bool = False,
    ) -> int:
        conn = self._connect()
        staged_count = 0
        try:
            conn.execute("BEGIN IMMEDIATE")
            gen_row = conn.execute(
                "SELECT duplicate_keys_json FROM sync_generations "
                "WHERE tenant_id = ? AND filial_id = ? AND stream_name = ? AND sync_generation = ?",
                (tenant_id, checkpoint_filial_id, stream_name, sync_generation),
            ).fetchone()
            dups: list[str] = (
                json.loads(str(gen_row[0])) if gen_row and gen_row[0] else []
            )
            for row in rows:
                row_fid = str(row.get("filial_id") or checkpoint_filial_id)
                eid = str(row[entity_id_key])
                amt = _parse_optional_decimal(row, amount_key)
                conn.execute(
                    "INSERT INTO raw_staging("
                    "run_id, tenant_id, filial_id, stream_name, sync_generation, "
                    "entity_id, payload) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        run_id,
                        tenant_id,
                        row_fid,
                        stream_name,
                        sync_generation,
                        eid,
                        json.dumps(dict(row), default=str),
                    ),
                )
                staged_count += 1
                if simulate_failure_after_stage:
                    raise RuntimeError("Simulated mid-transaction failure after stage")

                if record_duplicates:
                    exists = conn.execute(
                        "SELECT 1 FROM staged_orders WHERE tenant_id = ? "
                        "AND checkpoint_filial_id = ? AND stream_name = ? "
                        "AND sync_generation = ? AND row_filial_id = ? AND deal_id = ?",
                        (
                            tenant_id,
                            checkpoint_filial_id,
                            stream_name,
                            sync_generation,
                            row_fid,
                            eid,
                        ),
                    ).fetchone()
                    if exists and len(dups) < 50:
                        dups.append(f"{row_fid}:{eid}")

                conn.execute(
                    "INSERT INTO staged_orders("
                    "tenant_id, checkpoint_filial_id, stream_name, sync_generation, "
                    "row_filial_id, deal_id, external_id, deal_time, status, total_amount) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(tenant_id, checkpoint_filial_id, stream_name, "
                    "sync_generation, row_filial_id, deal_id) DO UPDATE SET "
                    "external_id = excluded.external_id, deal_time = excluded.deal_time, "
                    "status = excluded.status, total_amount = excluded.total_amount",
                    (
                        tenant_id,
                        checkpoint_filial_id,
                        stream_name,
                        sync_generation,
                        row_fid,
                        eid,
                        str(row.get("external_id", "")),
                        str(row.get("deal_time", "")),
                        str(row.get("status", "")),
                        format(amt, "f"),
                    ),
                )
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
                "UPDATE sync_generations SET pages_fetched = pages_fetched + 1, "
                "rows_staged = rows_staged + ?, extraction_completed = ?, "
                "status = CASE WHEN ? = 1 THEN 'extracted' ELSE status END, "
                "duplicate_keys_json = ? "
                "WHERE tenant_id = ? AND filial_id = ? AND stream_name = ? AND sync_generation = ?",
                (
                    staged_count,
                    1 if extraction_completed else 0,
                    1 if extraction_completed else 0,
                    json.dumps(dups[:50]),
                    tenant_id,
                    checkpoint_filial_id,
                    stream_name,
                    sync_generation,
                ),
            )
            conn.execute(
                "INSERT INTO sync_checkpoints("
                "tenant_id, filial_id, stream_name, next_cursor, extraction_completed, "
                "sync_generation, authorized_filials_digest, window_bookmark, operation_id, "
                "filter_hash, contract_hash, strict_single_branch, continuation_json, published) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0) "
                "ON CONFLICT(tenant_id, filial_id, stream_name) DO UPDATE SET "
                "next_cursor = excluded.next_cursor, "
                "extraction_completed = excluded.extraction_completed, "
                "sync_generation = excluded.sync_generation, "
                "authorized_filials_digest = excluded.authorized_filials_digest, "
                "window_bookmark = excluded.window_bookmark, "
                "operation_id = excluded.operation_id, "
                "filter_hash = excluded.filter_hash, "
                "contract_hash = excluded.contract_hash, "
                "strict_single_branch = excluded.strict_single_branch, "
                "continuation_json = excluded.continuation_json, "
                "published = 0",
                (
                    tenant_id,
                    checkpoint_filial_id,
                    stream_name,
                    next_cursor,
                    1 if extraction_completed else 0,
                    sync_generation,
                    scope_digest,
                    window_bookmark,
                    operation_id,
                    filter_hash,
                    contract_hash,
                    1 if strict_single_branch else 0,
                    continuation_json,
                ),
            )
            conn.commit()
            return staged_count
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()

    def publish_generation(
        self,
        *,
        tenant_id: str,
        checkpoint_filial_id: str,
        stream_name: str,
        sync_generation: int,
        snapshot_mode: str,
        authorized_filial_ids: frozenset[str],
        scope_digest: str,
        strict_single_branch: bool,
        operation_id: str,
        filter_hash: str,
        contract_hash: str,
        continuation_json: str,
        retain_generations: int = 2,
        simulate_failure_during_publication: bool = False,
    ) -> int:
        if not authorized_filial_ids:
            raise OrganizationScopeError("Cannot publish with empty authorized_filial_ids")
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            act_row = conn.execute(
                "SELECT active_generation FROM sync_active_generations "
                "WHERE tenant_id = ? AND filial_id = ? AND stream_name = ?",
                (tenant_id, checkpoint_filial_id, stream_name),
            ).fetchone()
            cur_active = int(act_row[0]) if act_row else 0
            if cur_active >= sync_generation:
                raise ConfigurationError(
                    f"Generation conflict: active generation {cur_active} >= {sync_generation}"
                )

            staged = conn.execute(
                "SELECT row_filial_id, deal_id, external_id, deal_time, status, total_amount "
                "FROM staged_orders "
                "WHERE tenant_id = ? AND checkpoint_filial_id = ? "
                "AND stream_name = ? AND sync_generation = ?",
                (tenant_id, checkpoint_filial_id, stream_name, sync_generation),
            ).fetchall()

            for rf, *_ in staged:
                if str(rf) not in authorized_filial_ids:
                    raise OrganizationScopeError(
                        "Cannot publish row belonging to unauthorized filial_id",
                        operation_id=operation_id,
                    )

            if snapshot_mode == "full":
                filial_json = json.dumps(sorted(authorized_filial_ids))
                conn.execute(
                    "DELETE FROM fact_orders WHERE tenant_id = ? AND stream_name = ? "
                    "AND filial_id IN (SELECT value FROM json_each(?))",
                    (tenant_id, stream_name, filial_json),
                )

            if simulate_failure_during_publication:
                raise RuntimeError("Simulated mid-publication failure before commit")

            for rf, did, ext, dtime, st, amt in staged:
                conn.execute(
                    "INSERT INTO fact_orders("
                    "tenant_id, stream_name, filial_id, deal_id, "
                    "external_id, deal_time, status, total_amount, sync_generation) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(tenant_id, stream_name, filial_id, deal_id) DO UPDATE SET "
                    "external_id = excluded.external_id, deal_time = excluded.deal_time, "
                    "status = excluded.status, total_amount = excluded.total_amount, "
                    "sync_generation = excluded.sync_generation",
                    (tenant_id, stream_name, rf, did, ext, dtime, st, amt, sync_generation),
                )

            conn.execute(
                "INSERT INTO sync_active_generations("
                "tenant_id, filial_id, stream_name, active_generation) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(tenant_id, filial_id, stream_name) DO UPDATE SET "
                "active_generation = excluded.active_generation",
                (tenant_id, checkpoint_filial_id, stream_name, sync_generation),
            )
            conn.execute(
                "UPDATE sync_generations SET status = 'superseded' "
                "WHERE tenant_id = ? AND filial_id = ? AND stream_name = ? "
                "AND sync_generation < ? AND status = 'published'",
                (tenant_id, checkpoint_filial_id, stream_name, sync_generation),
            )
            conn.execute(
                "UPDATE sync_generations SET status = 'published', extraction_completed = 1 "
                "WHERE tenant_id = ? AND filial_id = ? AND stream_name = ? AND sync_generation = ?",
                (tenant_id, checkpoint_filial_id, stream_name, sync_generation),
            )
            conn.execute(
                "UPDATE sync_checkpoints SET next_cursor = '-1', extraction_completed = 1, "
                "published = 1, authorized_filials_digest = ?, operation_id = ?, "
                "filter_hash = ?, contract_hash = ?, strict_single_branch = ?, "
                "continuation_json = ? "
                "WHERE tenant_id = ? AND filial_id = ? AND stream_name = ?",
                (
                    scope_digest,
                    operation_id,
                    filter_hash,
                    contract_hash,
                    1 if strict_single_branch else 0,
                    continuation_json,
                    tenant_id,
                    checkpoint_filial_id,
                    stream_name,
                ),
            )

            min_keep = sync_generation - max(1, retain_generations) + 1
            conn.execute(
                "DELETE FROM staged_orders "
                "WHERE tenant_id = ? AND checkpoint_filial_id = ? AND stream_name = ? "
                "AND sync_generation < ?",
                (tenant_id, checkpoint_filial_id, stream_name, min_keep),
            )
            conn.execute(
                "DELETE FROM source_manifest "
                "WHERE tenant_id = ? AND filial_id = ? AND stream_name = ? "
                "AND sync_generation < ?",
                (tenant_id, checkpoint_filial_id, stream_name, min_keep),
            )
            conn.commit()
            return len(staged)
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()


class PostgresSyncStorage:
    """Real PostgreSQL SyncStorageAdapter using psycopg + pg_advisory_lock."""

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
        self._thread_lock = threading.Lock()
        self._stream_locks: dict[tuple[str, str, str], threading.Lock] = {}
        self.init_schema()

    def _connect(self) -> Any:
        return self._psycopg.connect(self.dsn)

    @staticmethod
    def _advisory_key(tenant_id: str, filial_id: str, stream_name: str) -> int:
        raw = f"{tenant_id}|{filial_id}|{stream_name}".encode()
        digest = hashlib.sha256(raw).digest()[:8]
        return int.from_bytes(digest, "big", signed=True)

    def schema_version(self) -> int:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.sync_schema_migrations')")
            reg = cur.fetchone()
            if not reg or reg[0] is None:
                cur.execute("SELECT to_regclass('public.fact_orders')")
                old_tbl = cur.fetchone()
                return 1 if old_tbl and old_tbl[0] is not None else 0
            cur.execute("SELECT COALESCE(MAX(version), 0) FROM sync_schema_migrations")
            row = cur.fetchone()
            return int(row[0]) if row else 0

    def init_schema(self) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT to_regclass('public.sync_schema_migrations')")
                reg = cur.fetchone()
                if reg and reg[0] is not None:
                    cur.execute("SELECT COALESCE(MAX(version), 0) FROM sync_schema_migrations")
                    ver_row = cur.fetchone()
                    ver = int(ver_row[0]) if ver_row else 0
                    if ver > SYNC_SCHEMA_VERSION:
                        raise ConfigurationError(
                            f"PostgreSQL schema version {ver} > supported v{SYNC_SCHEMA_VERSION}"
                        )

                # Non-destructive v1 -> v2 migration on existing fact_orders
                cur.execute("SELECT to_regclass('public.fact_orders')")
                fo_reg = cur.fetchone()
                if fo_reg and fo_reg[0] is not None:
                    cur.execute(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = 'fact_orders'"
                    )
                    fo_cols = {str(r[0]) for r in cur.fetchall()}
                    if "stream_name" not in fo_cols:
                        cur.execute(
                            "ALTER TABLE fact_orders "
                            "ADD COLUMN stream_name TEXT NOT NULL DEFAULT 'v2_order_list'"
                        )
                        cur.execute(
                            "ALTER TABLE fact_orders "
                            "ADD COLUMN IF NOT EXISTS sync_generation INTEGER NOT NULL DEFAULT 1"
                        )
                        cur.execute(
                            """
                            UPDATE fact_orders f
                            SET stream_name = cp.stream_name,
                                sync_generation = cp.sync_generation
                            FROM (
                                SELECT tenant_id, filial_id,
                                       MIN(stream_name) AS stream_name,
                                       MAX(sync_generation) AS sync_generation
                                FROM sync_checkpoints
                                GROUP BY tenant_id, filial_id
                                HAVING COUNT(DISTINCT stream_name) = 1
                            ) cp
                            WHERE f.tenant_id = cp.tenant_id AND f.filial_id = cp.filial_id
                            """
                        )
                        cur.execute(
                            "ALTER TABLE fact_orders DROP CONSTRAINT IF EXISTS fact_orders_pkey"
                        )
                        cur.execute(
                            "ALTER TABLE fact_orders "
                            "ADD PRIMARY KEY (tenant_id, stream_name, filial_id, deal_id)"
                        )

                # Execute canonical DDL & idempotent v2 columns for sync_checkpoints / raw_staging
                cur.execute(self.DDL)
                for alter_sql in (
                    "ALTER TABLE sync_checkpoints ADD COLUMN IF NOT EXISTS "
                    "authorized_filials_digest TEXT NOT NULL DEFAULT ''",
                    "ALTER TABLE sync_checkpoints ADD COLUMN IF NOT EXISTS "
                    "window_bookmark TEXT NOT NULL DEFAULT ''",
                    "ALTER TABLE sync_checkpoints ADD COLUMN IF NOT EXISTS "
                    "operation_id TEXT NOT NULL DEFAULT ''",
                    "ALTER TABLE sync_checkpoints ADD COLUMN IF NOT EXISTS "
                    "filter_hash TEXT NOT NULL DEFAULT ''",
                    "ALTER TABLE sync_checkpoints ADD COLUMN IF NOT EXISTS "
                    "contract_hash TEXT NOT NULL DEFAULT ''",
                    "ALTER TABLE sync_checkpoints ADD COLUMN IF NOT EXISTS "
                    "strict_single_branch BOOLEAN NOT NULL DEFAULT TRUE",
                    "ALTER TABLE sync_checkpoints ADD COLUMN IF NOT EXISTS "
                    "continuation_json TEXT NOT NULL DEFAULT ''",
                    "ALTER TABLE sync_checkpoints ADD COLUMN IF NOT EXISTS "
                    "published BOOLEAN NOT NULL DEFAULT FALSE",
                    "ALTER TABLE sync_checkpoints ADD COLUMN IF NOT EXISTS "
                    "updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()",
                    "ALTER TABLE raw_staging ADD COLUMN IF NOT EXISTS "
                    "sync_generation INTEGER NOT NULL DEFAULT 1",
                ):
                    cur.execute(alter_sql)
                cur.execute(
                    """
                    INSERT INTO sync_active_generations(
                        tenant_id, filial_id, stream_name, active_generation
                    )
                    SELECT tenant_id, filial_id, stream_name, sync_generation
                    FROM sync_checkpoints
                    WHERE extraction_completed = TRUE AND next_cursor = '-1'
                    ON CONFLICT (tenant_id, filial_id, stream_name) DO NOTHING
                    """
                )
                cur.execute(
                    "INSERT INTO sync_schema_migrations(version, description) "
                    "VALUES (%s, %s) ON CONFLICT (version) DO NOTHING",
                    (
                        SYNC_SCHEMA_VERSION,
                        "Atomic staged generations, stream-scoped facts, & leases",
                    ),
                )
            conn.commit()

    @contextmanager
    def acquire_stream_lock(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        timeout_seconds: float = 10.0,
    ) -> Iterator[None]:
        key = (tenant_id, filial_id, stream_name)
        with self._thread_lock:
            t_lock = self._stream_locks.setdefault(key, threading.Lock())
        if not t_lock.acquire(timeout=timeout_seconds):
            raise ConfigurationError("Timed out waiting for process stream lock")
        adv_key = self._advisory_key(tenant_id, filial_id, stream_name)
        lock_conn = self._connect()
        try:
            deadline = time.monotonic() + timeout_seconds
            while True:
                with lock_conn.cursor() as cur:
                    cur.execute("SELECT pg_try_advisory_lock(%s)", (adv_key,))
                    got = bool(cur.fetchone()[0])
                if got:
                    break
                if time.monotonic() >= deadline:
                    raise ConfigurationError(
                        "Timed out acquiring PostgreSQL advisory lock for stream"
                    )
                time.sleep(0.02)
            try:
                yield
            finally:
                with lock_conn.cursor() as cur:
                    cur.execute("SELECT pg_advisory_unlock(%s)", (adv_key,))
                lock_conn.commit()
        finally:
            lock_conn.close()
            t_lock.release()

    def load_checkpoint(
        self, *, tenant_id: str, filial_id: str, stream_name: str
    ) -> SyncCheckpoint | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT next_cursor, extraction_completed, sync_generation, "
                "authorized_filials_digest, window_bookmark, operation_id, filter_hash, "
                "contract_hash, strict_single_branch, continuation_json, published "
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
                operation_id=str(row[5]),
                filter_hash=str(row[6]),
                contract_hash=str(row[7]),
                strict_single_branch=bool(row[8]),
                continuation_json=str(row[9]),
                published=bool(row[10]),
            )

    def load_active_generation(
        self, *, tenant_id: str, filial_id: str, stream_name: str
    ) -> int | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT active_generation FROM sync_active_generations "
                "WHERE tenant_id = %s AND filial_id = %s AND stream_name = %s",
                (tenant_id, filial_id, stream_name),
            )
            row = cur.fetchone()
            return int(row[0]) if row else None

    def next_generation_number(
        self, *, tenant_id: str, filial_id: str, stream_name: str
    ) -> int:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT COALESCE(MAX(sync_generation), 0) FROM sync_generations "
                "WHERE tenant_id = %s AND filial_id = %s AND stream_name = %s",
                (tenant_id, filial_id, stream_name),
            )
            g1 = int(cur.fetchone()[0])
            cur.execute(
                "SELECT COALESCE(MAX(active_generation), 0) FROM sync_active_generations "
                "WHERE tenant_id = %s AND filial_id = %s AND stream_name = %s",
                (tenant_id, filial_id, stream_name),
            )
            g2 = int(cur.fetchone()[0])
            return max(g1, g2) + 1

    def begin_generation(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        sync_generation: int,
        operation_id: str,
        snapshot_mode: str,
        filter_hash: str,
        contract_hash: str,
        scope_digest: str,
        strict_single_branch: bool,
    ) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO sync_generations("
                    "tenant_id, filial_id, stream_name, sync_generation, operation_id, "
                    "snapshot_mode, filter_hash, contract_hash, authorized_filials_digest, "
                    "strict_single_branch, status) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'staging') "
                    "ON CONFLICT (tenant_id, filial_id, stream_name, sync_generation) DO NOTHING",
                    (
                        tenant_id,
                        filial_id,
                        stream_name,
                        sync_generation,
                        operation_id,
                        snapshot_mode,
                        filter_hash,
                        contract_hash,
                        scope_digest,
                        strict_single_branch,
                    ),
                )
            conn.commit()

    def mark_generation_status(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        sync_generation: int,
        status: str,
    ) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE sync_generations SET status = %s "
                    "WHERE tenant_id = %s AND filial_id = %s "
                    "AND stream_name = %s AND sync_generation = %s",
                    (status, tenant_id, filial_id, stream_name, sync_generation),
                )
            conn.commit()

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

    def load_staged_records(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        sync_generation: int,
    ) -> dict[tuple[str, str], Decimal]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT row_filial_id, deal_id, total_amount FROM staged_orders "
                "WHERE tenant_id = %s AND checkpoint_filial_id = %s "
                "AND stream_name = %s AND sync_generation = %s",
                (tenant_id, filial_id, stream_name, sync_generation),
            )
            return {(str(r[0]), str(r[1])): Decimal(str(r[2])) for r in cur.fetchall()}

    def load_generation_duplicates(
        self,
        *,
        tenant_id: str,
        filial_id: str,
        stream_name: str,
        sync_generation: int,
    ) -> tuple[str, ...]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT duplicate_keys_json FROM sync_generations "
                "WHERE tenant_id = %s AND filial_id = %s "
                "AND stream_name = %s AND sync_generation = %s",
                (tenant_id, filial_id, stream_name, sync_generation),
            )
            row = cur.fetchone()
            if not row or not row[0]:
                return ()
            data = json.loads(str(row[0]))
            return tuple(str(x) for x in data[:50]) if isinstance(data, list) else ()

    def load_target_records(
        self,
        *,
        tenant_id: str,
        stream_name: str,
        authorized_filial_ids: frozenset[str],
    ) -> dict[tuple[str, str], Decimal]:
        if not authorized_filial_ids:
            return {}
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT filial_id, deal_id, total_amount FROM fact_orders "
                "WHERE tenant_id = %s AND stream_name = %s AND filial_id = ANY(%s)",
                (tenant_id, stream_name, sorted(authorized_filial_ids)),
            )
            return {(str(r[0]), str(r[1])): Decimal(str(r[2])) for r in cur.fetchall()}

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
                        "sync_generation, row_filial_id, deal_id) DO NOTHING",
                        (tenant_id, filial_id, stream_name, sync_generation, rf, did, val),
                    )
            conn.commit()

    def stage_page(
        self,
        *,
        run_id: str,
        tenant_id: str,
        checkpoint_filial_id: str,
        stream_name: str,
        sync_generation: int,
        operation_id: str,
        filter_hash: str,
        contract_hash: str,
        scope_digest: str,
        strict_single_branch: bool,
        next_cursor: str,
        extraction_completed: bool,
        window_bookmark: str,
        continuation_json: str,
        rows: Sequence[Mapping[str, Any]],
        entity_id_key: str,
        amount_key: str,
        record_duplicates: bool = True,
        simulate_failure_after_stage: bool = False,
    ) -> int:
        staged_count = 0
        with self._connect() as conn:
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT duplicate_keys_json FROM sync_generations "
                        "WHERE tenant_id = %s AND filial_id = %s "
                        "AND stream_name = %s AND sync_generation = %s",
                        (tenant_id, checkpoint_filial_id, stream_name, sync_generation),
                    )
                    g_row = cur.fetchone()
                    dups: list[str] = json.loads(str(g_row[0])) if g_row and g_row[0] else []

                    for row in rows:
                        row_fid = str(row.get("filial_id") or checkpoint_filial_id)
                        eid = str(row[entity_id_key])
                        amt = _parse_optional_decimal(row, amount_key)
                        cur.execute(
                            "INSERT INTO raw_staging("
                            "run_id, tenant_id, filial_id, stream_name, "
                            "sync_generation, entity_id, payload) "
                            "VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb) "
                            "ON CONFLICT(run_id, tenant_id, filial_id, stream_name, entity_id) "
                            "DO UPDATE SET payload = EXCLUDED.payload, "
                            "sync_generation = EXCLUDED.sync_generation",
                            (
                                run_id,
                                tenant_id,
                                row_fid,
                                stream_name,
                                sync_generation,
                                eid,
                                json.dumps(dict(row), default=str),
                            ),
                        )
                        staged_count += 1
                        if simulate_failure_after_stage:
                            raise RuntimeError("Simulated mid-transaction failure after stage")

                        if record_duplicates:
                            cur.execute(
                                "SELECT 1 FROM staged_orders WHERE tenant_id = %s "
                                "AND checkpoint_filial_id = %s AND stream_name = %s "
                                "AND sync_generation = %s AND row_filial_id = %s AND deal_id = %s",
                                (
                                    tenant_id,
                                    checkpoint_filial_id,
                                    stream_name,
                                    sync_generation,
                                    row_fid,
                                    eid,
                                ),
                            )
                            if cur.fetchone() and len(dups) < 50:
                                dups.append(f"{row_fid}:{eid}")

                        cur.execute(
                            "INSERT INTO staged_orders("
                            "tenant_id, checkpoint_filial_id, stream_name, sync_generation, "
                            "row_filial_id, deal_id, external_id, deal_time, status, total_amount) "
                            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                            "ON CONFLICT(tenant_id, checkpoint_filial_id, stream_name, "
                            "sync_generation, row_filial_id, deal_id) DO UPDATE SET "
                            "external_id = EXCLUDED.external_id, deal_time = EXCLUDED.deal_time, "
                            "status = EXCLUDED.status, total_amount = EXCLUDED.total_amount",
                            (
                                tenant_id,
                                checkpoint_filial_id,
                                stream_name,
                                sync_generation,
                                row_fid,
                                eid,
                                str(row.get("external_id", "")),
                                str(row.get("deal_time", "")),
                                str(row.get("status", "")),
                                amt,
                            ),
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
                        "UPDATE sync_generations SET pages_fetched = pages_fetched + 1, "
                        "rows_staged = rows_staged + %s, extraction_completed = %s, "
                        "status = CASE WHEN %s THEN 'extracted' ELSE status END, "
                        "duplicate_keys_json = %s "
                        "WHERE tenant_id = %s AND filial_id = %s "
                        "AND stream_name = %s AND sync_generation = %s",
                        (
                            staged_count,
                            extraction_completed,
                            extraction_completed,
                            json.dumps(dups[:50]),
                            tenant_id,
                            checkpoint_filial_id,
                            stream_name,
                            sync_generation,
                        ),
                    )
                    cur.execute(
                        "INSERT INTO sync_checkpoints("
                        "tenant_id, filial_id, stream_name, next_cursor, extraction_completed, "
                        "sync_generation, authorized_filials_digest, window_bookmark, "
                        "operation_id, filter_hash, contract_hash, strict_single_branch, "
                        "continuation_json, published) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, FALSE) "
                        "ON CONFLICT(tenant_id, filial_id, stream_name) DO UPDATE SET "
                        "next_cursor = EXCLUDED.next_cursor, "
                        "extraction_completed = EXCLUDED.extraction_completed, "
                        "sync_generation = EXCLUDED.sync_generation, "
                        "authorized_filials_digest = EXCLUDED.authorized_filials_digest, "
                        "window_bookmark = EXCLUDED.window_bookmark, "
                        "operation_id = EXCLUDED.operation_id, "
                        "filter_hash = EXCLUDED.filter_hash, "
                        "contract_hash = EXCLUDED.contract_hash, "
                        "strict_single_branch = EXCLUDED.strict_single_branch, "
                        "continuation_json = EXCLUDED.continuation_json, "
                        "published = FALSE",
                        (
                            tenant_id,
                            checkpoint_filial_id,
                            stream_name,
                            next_cursor,
                            extraction_completed,
                            sync_generation,
                            scope_digest,
                            window_bookmark,
                            operation_id,
                            filter_hash,
                            contract_hash,
                            strict_single_branch,
                            continuation_json,
                        ),
                    )
                conn.commit()
                return staged_count
            except Exception:
                conn.rollback()
                raise

    def publish_generation(
        self,
        *,
        tenant_id: str,
        checkpoint_filial_id: str,
        stream_name: str,
        sync_generation: int,
        snapshot_mode: str,
        authorized_filial_ids: frozenset[str],
        scope_digest: str,
        strict_single_branch: bool,
        operation_id: str,
        filter_hash: str,
        contract_hash: str,
        continuation_json: str,
        retain_generations: int = 2,
        simulate_failure_during_publication: bool = False,
    ) -> int:
        if not authorized_filial_ids:
            raise OrganizationScopeError("Cannot publish with empty authorized_filial_ids")
        with self._connect() as conn:
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT active_generation FROM sync_active_generations "
                        "WHERE tenant_id = %s AND filial_id = %s AND stream_name = %s FOR UPDATE",
                        (tenant_id, checkpoint_filial_id, stream_name),
                    )
                    act_row = cur.fetchone()
                    cur_active = int(act_row[0]) if act_row else 0
                    if cur_active >= sync_generation:
                        raise ConfigurationError(
                            f"Generation conflict: active {cur_active} >= {sync_generation}"
                        )

                    cur.execute(
                        "SELECT row_filial_id, deal_id, external_id, deal_time, "
                        "status, total_amount FROM staged_orders "
                        "WHERE tenant_id = %s AND checkpoint_filial_id = %s "
                        "AND stream_name = %s AND sync_generation = %s",
                        (tenant_id, checkpoint_filial_id, stream_name, sync_generation),
                    )
                    staged = cur.fetchall()
                    for rf, *_ in staged:
                        if str(rf) not in authorized_filial_ids:
                            raise OrganizationScopeError(
                                "Cannot publish row belonging to unauthorized filial_id",
                                operation_id=operation_id,
                            )

                    if snapshot_mode == "full":
                        cur.execute(
                            "DELETE FROM fact_orders "
                            "WHERE tenant_id = %s AND stream_name = %s AND filial_id = ANY(%s)",
                            (tenant_id, stream_name, sorted(authorized_filial_ids)),
                        )

                    if simulate_failure_during_publication:
                        raise RuntimeError("Simulated mid-publication failure before commit")

                    for rf, did, ext, dtime, st, amt in staged:
                        cur.execute(
                            self.UPSERT_ORDER_SQL,
                            {
                                "tenant_id": tenant_id,
                                "stream_name": stream_name,
                                "filial_id": rf,
                                "deal_id": did,
                                "external_id": ext,
                                "deal_time": dtime,
                                "status": st,
                                "total_amount": amt,
                                "sync_generation": sync_generation,
                            },
                        )

                    cur.execute(
                        "INSERT INTO sync_active_generations("
                        "tenant_id, filial_id, stream_name, active_generation) "
                        "VALUES (%s, %s, %s, %s) "
                        "ON CONFLICT(tenant_id, filial_id, stream_name) DO UPDATE SET "
                        "active_generation = EXCLUDED.active_generation, "
                        "published_at = NOW()",
                        (tenant_id, checkpoint_filial_id, stream_name, sync_generation),
                    )
                    cur.execute(
                        "UPDATE sync_generations SET status = 'superseded' "
                        "WHERE tenant_id = %s AND filial_id = %s AND stream_name = %s "
                        "AND sync_generation < %s AND status = 'published'",
                        (tenant_id, checkpoint_filial_id, stream_name, sync_generation),
                    )
                    cur.execute(
                        "UPDATE sync_generations SET status = 'published', "
                        "extraction_completed = TRUE, published_at = NOW() "
                        "WHERE tenant_id = %s AND filial_id = %s AND stream_name = %s "
                        "AND sync_generation = %s",
                        (tenant_id, checkpoint_filial_id, stream_name, sync_generation),
                    )
                    cur.execute(
                        "UPDATE sync_checkpoints SET next_cursor = '-1', "
                        "extraction_completed = TRUE, published = TRUE, "
                        "authorized_filials_digest = %s, operation_id = %s, "
                        "filter_hash = %s, contract_hash = %s, strict_single_branch = %s, "
                        "continuation_json = %s, updated_at = NOW() "
                        "WHERE tenant_id = %s AND filial_id = %s AND stream_name = %s",
                        (
                            scope_digest,
                            operation_id,
                            filter_hash,
                            contract_hash,
                            strict_single_branch,
                            continuation_json,
                            tenant_id,
                            checkpoint_filial_id,
                            stream_name,
                        ),
                    )

                    min_keep = sync_generation - max(1, retain_generations) + 1
                    cur.execute(
                        "DELETE FROM staged_orders "
                        "WHERE tenant_id = %s AND checkpoint_filial_id = %s "
                        "AND stream_name = %s AND sync_generation < %s",
                        (tenant_id, checkpoint_filial_id, stream_name, min_keep),
                    )
                    cur.execute(
                        "DELETE FROM source_manifest "
                        "WHERE tenant_id = %s AND filial_id = %s "
                        "AND stream_name = %s AND sync_generation < %s",
                        (tenant_id, checkpoint_filial_id, stream_name, min_keep),
                    )
                conn.commit()
                return len(staged)
            except Exception:
                conn.rollback()
                raise


@dataclass
class SynchronizationEngine:
    """Atomic generation-based synchronization coordinator combining SDK & SyncStorageAdapter."""

    client: SmartUpClient
    storage: SyncStorageAdapter
    retain_generations: int = 2
    lock_timeout_seconds: float = 10.0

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
        simulate_failure_during_publication: bool = False,
    ) -> SyncRunOutcome:
        """Execute lock-coordinated streaming staging, reconciliation, & atomic publication."""
        org = self.client.config.organization
        op = self.client.registry.get(operation_id)
        scope_model = classify_org_scope_model(op)
        s_name = stream_name or operation_id
        req_payload = dict(payload or {})
        scope_digest = compute_scope_digest(org)
        auth_branches = _authorized_branches_for_org(org)
        filter_hash = compute_request_filter_hash(req_payload)
        _, _, contract_hash = self.client.registry.contract_hashes(op.id)

        with self.storage.acquire_stream_lock(
            tenant_id=org.tenant_id,
            filial_id=org.filial_id,
            stream_name=s_name,
            timeout_seconds=self.lock_timeout_seconds,
        ):
            cp = self.storage.load_checkpoint(
                tenant_id=org.tenant_id, filial_id=org.filial_id, stream_name=s_name
            )
            active_pub_gen = self.storage.load_active_generation(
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

            # Scope compatibility check on existing checkpoint when not explicitly starting fresh
            if (
                cp is not None
                and not start_new_generation
                and cp.authorized_filials_digest != scope_digest
            ):
                empty_report = self.reconcile(
                    stream_name=s_name,
                    expected_records=prior_manifest,
                    duplicate_source_ids=(),
                    extraction_completed=prior_completed,
                    mode=snapshot_mode,
                    expected_cursor=cp.next_cursor,
                    sync_generation=prior_gen,
                    authorized_filial_ids=auth_branches,
                    is_no_op_resume=(cp.next_cursor == "-1" and cp.extraction_completed),
                )
                return SyncRunOutcome(
                    tenant_id=org.tenant_id,
                    requested_filial_id=org.filial_id,
                    stream_name=s_name,
                    operation_id=operation_id,
                    sync_generation=prior_gen,
                    active_published_generation=active_pub_gen,
                    run_outcome="scope_changed",
                    pages_fetched=0,
                    rows_staged=0,
                    rows_published=0,
                    final_cursor=cp.next_cursor,
                    extraction_completed=prior_completed,
                    storage_backend=self.storage.backend_name,
                    reconciliation=empty_report,
                )

            # No-op resume for already published complete checkpoint
            if prior_cursor == "-1" and prior_completed and not start_new_generation:
                report = self.reconcile(
                    stream_name=s_name,
                    expected_records=prior_manifest,
                    duplicate_source_ids=(),
                    extraction_completed=prior_completed,
                    mode=snapshot_mode,
                    expected_cursor="-1",
                    sync_generation=prior_gen,
                    authorized_filial_ids=auth_branches,
                    is_no_op_resume=True,
                )
                return SyncRunOutcome(
                    tenant_id=org.tenant_id,
                    requested_filial_id=org.filial_id,
                    stream_name=s_name,
                    operation_id=operation_id,
                    sync_generation=prior_gen,
                    active_published_generation=active_pub_gen,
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

            resume_cont: ContinuationState | None = None
            resuming_partial_page = False
            if start_new_generation or cp is None:
                active_gen = self.storage.next_generation_number(
                    tenant_id=org.tenant_id, filial_id=org.filial_id, stream_name=s_name
                )
                active_manifest = (
                    self.storage.load_manifest(
                        tenant_id=org.tenant_id,
                        filial_id=org.filial_id,
                        stream_name=s_name,
                        sync_generation=active_pub_gen,
                    )
                    if (active_pub_gen is not None and snapshot_mode == "incremental")
                    else {}
                )
                prior_baseline = active_manifest
                start_cursor = "0"
            else:
                active_gen = cp.sync_generation
                if cp.operation_id and cp.operation_id != operation_id:
                    raise PaginationError(
                        "Cannot resume checkpoint created by a different operation",
                        operation_id=operation_id,
                    )
                if cp.continuation_json:
                    resume_cont = ContinuationState.from_json(cp.continuation_json)
                    resume_cont.assert_compatible(
                        operation_id=operation_id,
                        mode=op.pagination.mode,
                        filter_hash=filter_hash,
                        contract_hash=contract_hash,
                        scope_digest=scope_digest,
                        sync_generation=active_gen,
                    )
                    resuming_partial_page = resume_cont.partial_page_consumed
                    start_cursor = resume_cont.cursor
                else:
                    start_cursor = "0" if prior_cursor == "-1" else prior_cursor
                prior_baseline = prior_manifest

            self.storage.begin_generation(
                tenant_id=org.tenant_id,
                filial_id=org.filial_id,
                stream_name=s_name,
                sync_generation=active_gen,
                operation_id=operation_id,
                snapshot_mode=snapshot_mode,
                filter_hash=filter_hash,
                contract_hash=contract_hash,
                scope_digest=scope_digest,
                strict_single_branch=org.strict_single_branch,
            )
            if start_new_generation and snapshot_mode == "incremental" and prior_baseline:
                self.storage.seed_incremental_manifest(
                    tenant_id=org.tenant_id,
                    filial_id=org.filial_id,
                    stream_name=s_name,
                    sync_generation=active_gen,
                    baseline=prior_baseline,
                )

            # Stream pages incrementally without materializing entire dataset in RAM
            total_staged = 0
            pages_fetched = 0
            for page in self.client.stream_read_pages(
                operation_id,
                payload=req_payload,
                max_pages=max_pages,
                page_size=page_size,
                start_cursor=start_cursor,
                continuation=resume_cont,
                sync_generation=active_gen,
                scope_digest=scope_digest,
            ):
                pages_fetched = page.pagination.pages_fetched
                # Strict F-2-05: never silently assign missing filial_id on org-scoped endpoints
                is_global_ref = scope_model == OrgScopeModel.COMPANY_GLOBAL_REFERENCE
                page_rows_checked: list[dict[str, Any]] = []
                for raw_r in page.raw_rows:
                    raw_fid_val = raw_r.get("filial_id")
                    raw_fcode_val = raw_r.get("filial_code")
                    r_fid = (
                        str(raw_fid_val).strip()
                        if raw_fid_val is not None and str(raw_fid_val).strip()
                        else None
                    )
                    if (
                        r_fid is None
                        and raw_fcode_val is not None
                        and str(raw_fcode_val).strip()
                    ):
                        mapped_id = org.filial_id_for_code(str(raw_fcode_val).strip())
                        if mapped_id is not None:
                            r_fid = mapped_id
                    if r_fid is None:
                        if is_global_ref:
                            r_fid = org.filial_id
                        else:
                            raise OrganizationScopeError(
                                "Org-scoped sync stream row lacks explicit filial ownership",
                                operation_id=operation_id,
                            )
                    if r_fid not in auth_branches:
                        raise OrganizationScopeError(
                            "Returned row filial_id outside authorized OrganizationContext",
                            operation_id=operation_id,
                        )
                    copied = dict(raw_r)
                    copied["filial_id"] = r_fid
                    page_rows_checked.append(copied)

                cont_obj = page.pagination.continuation
                cont_json = cont_obj.to_json() if cont_obj is not None else ""
                page_cursor = (
                    "-1"
                    if page.pagination.completed
                    else (
                        page.pagination.next_cursor
                        or page.pagination.last_cursor
                        or start_cursor
                    )
                )
                staged_now = self.storage.stage_page(
                    run_id=run_id,
                    tenant_id=org.tenant_id,
                    checkpoint_filial_id=org.filial_id,
                    stream_name=s_name,
                    sync_generation=active_gen,
                    operation_id=operation_id,
                    filter_hash=filter_hash,
                    contract_hash=contract_hash,
                    scope_digest=scope_digest,
                    strict_single_branch=org.strict_single_branch,
                    next_cursor=page_cursor,
                    extraction_completed=page.pagination.completed,
                    window_bookmark=window_bookmark,
                    continuation_json=cont_json,
                    rows=page_rows_checked,
                    entity_id_key=entity_id_key,
                    amount_key=amount_key,
                    record_duplicates=(not resuming_partial_page),
                    simulate_failure_after_stage=simulate_failure_after_stage,
                )
                total_staged += staged_now
                resuming_partial_page = False

            pag = self.client.last_stream_pagination
            extraction_completed = bool(pag and pag.completed)
            final_cursor = (
                "-1"
                if extraction_completed
                else (
                    (pag.next_cursor or pag.last_cursor or start_cursor) if pag else start_cursor
                )
            )
            dup_keys = self.storage.load_generation_duplicates(
                tenant_id=org.tenant_id,
                filial_id=org.filial_id,
                stream_name=s_name,
                sync_generation=active_gen,
            )

            expected_manifest = self.storage.load_manifest(
                tenant_id=org.tenant_id,
                filial_id=org.filial_id,
                stream_name=s_name,
                sync_generation=active_gen,
            )
            staged_map = self.storage.load_staged_records(
                tenant_id=org.tenant_id,
                filial_id=org.filial_id,
                stream_name=s_name,
                sync_generation=active_gen,
            )

            if not extraction_completed:
                report = self.reconcile_expected_vs_actual(
                    expected_records=expected_manifest,
                    actual_records=staged_map,
                    duplicate_source_ids=dup_keys,
                    extraction_completed=False,
                    mode=snapshot_mode,
                    checkpoint_ok=True,
                    scope_ok=True,
                    sync_generation=active_gen,
                    is_no_op_resume=False,
                )
                return SyncRunOutcome(
                    tenant_id=org.tenant_id,
                    requested_filial_id=org.filial_id,
                    stream_name=s_name,
                    operation_id=operation_id,
                    sync_generation=active_gen,
                    active_published_generation=active_pub_gen,
                    run_outcome=report.verification_status,
                    pages_fetched=pages_fetched,
                    rows_staged=total_staged,
                    rows_published=0,
                    final_cursor=final_cursor,
                    extraction_completed=False,
                    storage_backend=self.storage.backend_name,
                    reconciliation=report,
                )

            # Pre-publication reconciliation against staged rows before touching fact_orders
            if snapshot_mode == "full":
                pre_actual = staged_map
            else:
                cur_target = self.storage.load_target_records(
                    tenant_id=org.tenant_id,
                    stream_name=s_name,
                    authorized_filial_ids=auth_branches,
                )
                pre_actual = {**cur_target, **staged_map}

            pre_report = self.reconcile_expected_vs_actual(
                expected_records=expected_manifest,
                actual_records=pre_actual,
                duplicate_source_ids=dup_keys,
                extraction_completed=True,
                mode=snapshot_mode,
                checkpoint_ok=True,
                scope_ok=True,
                sync_generation=active_gen,
                is_no_op_resume=False,
            )
            if not pre_report.reconciled:
                self.storage.mark_generation_status(
                    tenant_id=org.tenant_id,
                    filial_id=org.filial_id,
                    stream_name=s_name,
                    sync_generation=active_gen,
                    status="failed",
                )
                return SyncRunOutcome(
                    tenant_id=org.tenant_id,
                    requested_filial_id=org.filial_id,
                    stream_name=s_name,
                    operation_id=operation_id,
                    sync_generation=active_gen,
                    active_published_generation=active_pub_gen,
                    run_outcome="reconciliation_failed",
                    pages_fetched=pages_fetched,
                    rows_staged=total_staged,
                    rows_published=0,
                    final_cursor=final_cursor,
                    extraction_completed=True,
                    storage_backend=self.storage.backend_name,
                    reconciliation=pre_report,
                )

            # Atomic generation swap / upsert publication
            cont_final = pag.continuation.to_json() if (pag and pag.continuation) else ""
            published_cnt = self.storage.publish_generation(
                tenant_id=org.tenant_id,
                checkpoint_filial_id=org.filial_id,
                stream_name=s_name,
                sync_generation=active_gen,
                snapshot_mode=snapshot_mode,
                authorized_filial_ids=auth_branches,
                scope_digest=scope_digest,
                strict_single_branch=org.strict_single_branch,
                operation_id=operation_id,
                filter_hash=filter_hash,
                contract_hash=contract_hash,
                continuation_json=cont_final,
                retain_generations=self.retain_generations,
                simulate_failure_during_publication=simulate_failure_during_publication,
            )

            post_report = self.reconcile(
                stream_name=s_name,
                expected_records=expected_manifest,
                duplicate_source_ids=dup_keys,
                extraction_completed=True,
                mode=snapshot_mode,
                expected_cursor="-1",
                sync_generation=active_gen,
                authorized_filial_ids=auth_branches,
                is_no_op_resume=False,
            )
            outcome = (
                "newly_verified" if post_report.reconciled else post_report.verification_status
            )
            active_after = active_gen if post_report.reconciled else active_pub_gen
            return SyncRunOutcome(
                tenant_id=org.tenant_id,
                requested_filial_id=org.filial_id,
                stream_name=s_name,
                operation_id=operation_id,
                sync_generation=active_gen,
                active_published_generation=active_after,
                run_outcome=outcome,
                pages_fetched=pages_fetched,
                rows_staged=total_staged,
                rows_published=published_cnt,
                final_cursor="-1",
                extraction_completed=True,
                storage_backend=self.storage.backend_name,
                reconciliation=post_report,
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
        authorized_filial_ids: frozenset[str] | None = None,
        is_no_op_resume: bool = False,
    ) -> SyncReconciliationReport:
        org = self.client.config.organization
        auth_branches = authorized_filial_ids or _authorized_branches_for_org(org)
        expected_scope_digest = compute_scope_digest(org)
        target = self.storage.load_target_records(
            tenant_id=org.tenant_id,
            stream_name=stream_name,
            authorized_filial_ids=auth_branches,
        )
        cp = self.storage.load_checkpoint(
            tenant_id=org.tenant_id, filial_id=org.filial_id, stream_name=stream_name
        )
        checkpoint_ok = bool(
            cp is not None
            and cp.next_cursor == expected_cursor
            and cp.sync_generation == sync_generation
            and (not is_no_op_resume or (cp.extraction_completed and cp.published))
        )
        scope_ok = bool(cp is not None and cp.authorized_filials_digest == expected_scope_digest)
        return self.reconcile_expected_vs_actual(
            expected_records=expected_records,
            actual_records=target,
            duplicate_source_ids=duplicate_source_ids,
            extraction_completed=extraction_completed,
            mode=mode,
            checkpoint_ok=checkpoint_ok,
            scope_ok=scope_ok,
            sync_generation=sync_generation,
            is_no_op_resume=is_no_op_resume,
        )

    @staticmethod
    def reconcile_expected_vs_actual(
        *,
        expected_records: Mapping[tuple[str, str], Decimal],
        actual_records: Mapping[tuple[str, str], Decimal],
        duplicate_source_ids: tuple[str, ...],
        extraction_completed: bool,
        mode: str,
        checkpoint_ok: bool,
        scope_ok: bool,
        sync_generation: int,
        is_no_op_resume: bool,
    ) -> SyncReconciliationReport:
        missing = tuple(
            f"{fid}:{eid}" for fid, eid in sorted(set(expected_records) - set(actual_records))
        )
        excess = tuple(
            f"{fid}:{eid}" for fid, eid in sorted(set(actual_records) - set(expected_records))
        )
        mismatched = tuple(
            f"{fid}:{eid}"
            for (fid, eid) in sorted(set(expected_records) & set(actual_records))
            if expected_records[(fid, eid)] != actual_records[(fid, eid)]
        )
        exp_total = sum(expected_records.values(), Decimal("0"))
        act_total = sum(actual_records.values(), Decimal("0"))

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
