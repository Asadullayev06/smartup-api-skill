"""Reference Application C: PostgreSQL Synchronization Example (Mock-Backed).

Implements F42 (tenant + filial_id + stream checkpoint isolation, company-wide
stream modeling, cursor-cycle & duplicate-page guards, concurrency locking) and
F43 (exact record-set identity & Decimal sum reconciliation rejecting missing,
excess, duplicate, or corrupted records). Defaults to SQLite local simulation;
POSTGRES_DDL & SQL templates are validated separately when PostgreSQL CI runs.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import httpx

from smartup.catalog import load_catalog
from smartup.contracts import normalize_decimal_value
from smartup.models import CatalogDocument
from smartup.sdk.client import SmartUpClient
from smartup.sdk.config import SmartUpConfig
from smartup.sdk.errors import (
    OrganizationScopeError,
    PaginationError,
    ResponseValidationError,
    SmartUpError,
)
from smartup.sdk.policy import ExecutionPolicyEngine
from smartup.sdk.registry import OperationRegistry
from smartup.sdk.sync_engine import (
    POSTGRES_DDL as POSTGRES_DDL,
)
from smartup.sdk.sync_engine import (
    POSTGRES_UPSERT_ORDER_SQL as POSTGRES_UPSERT_ORDER_SQL,
)
from smartup.sdk.sync_engine import (
    compute_scope_digest,
)


@dataclass(frozen=True)
class ReconciliationReport:
    """Exact record identity and Decimal total verification result (F43, F50)."""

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
class SyncRunSummary:
    """Summary of one bounded mock-backed ETL sync and exact reconciliation run."""

    tenant_id: str
    stream_name: str
    stream_scope_model: str
    requested_filial_id: str
    sync_generation: int
    run_outcome: str
    pages_fetched: int
    rows_staged: int
    rows_upserted: int
    final_cursor: str
    extraction_completed: bool
    storage_backend: str
    postgres_live_verified: bool
    reconciliation: ReconciliationReport


class PostgresSyncSimulator:
    """Executes multi-tenant PostgreSQL ETL semantics locally via SQLite + MockTransport."""

    def __init__(
        self,
        db_path: Path,
        transport: httpx.MockTransport,
        *,
        allowed_filial_ids: set[str] | frozenset[str],
        tenant_id: str = "default_tenant",
        strict_single_branch: bool = True,
        catalog: CatalogDocument | None = None,
    ) -> None:
        if not isinstance(transport, httpx.MockTransport):
            raise TypeError(
                "PostgresSyncSimulator requires httpx.MockTransport; "
                "live SmartUp calls are suspended."
            )
        if not allowed_filial_ids:
            raise ValueError("allowed_filial_ids must explicitly restrict permitted branch IDs")
        if not tenant_id.strip():
            raise ValueError("tenant_id must be non-empty")
        self.db_path = db_path
        self.transport = transport
        self.tenant_id = tenant_id
        self.allowed_filial_ids = frozenset(allowed_filial_ids)
        self.strict_single_branch = strict_single_branch
        self.catalog = catalog or load_catalog()
        self._ops = {op.id: op for op in self.catalog.operations}
        self._init_db()

    def _scope_digest(self) -> str:
        from smartup.sdk.config import OrganizationContext

        ctx = OrganizationContext(
            tenant_id=self.tenant_id,
            filial_id=sorted(self.allowed_filial_ids)[0],
            allowed_filial_ids=self.allowed_filial_ids,
            strict_single_branch=self.strict_single_branch,
        )
        return compute_scope_digest(ctx)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=5.0, isolation_level=None)
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn

    def _init_db(self) -> None:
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

    def sync_orders_stream(
        self,
        *,
        filial_id: str,
        stream_name: str = "v2_order_list",
        page_limit: int = 50,
        max_pages: int = 20,
        snapshot_mode: str = "full",
        run_id: str = "run-1",
        start_new_generation: bool = False,
        fail_after_stage: bool = False,
    ) -> SyncRunSummary:
        if filial_id not in self.allowed_filial_ids:
            raise PermissionError(f"Requested filial_id '{filial_id}' is not authorized")
        if snapshot_mode not in ("full", "incremental"):
            raise ValueError("snapshot_mode must be 'full' or 'incremental'")

        op = self._ops["v2_order_list"]
        scope_digest = self._scope_digest()

        conn_read = self._connect()
        try:
            row = conn_read.execute(
                "SELECT next_cursor, extraction_completed, sync_generation, "
                "authorized_filials_digest FROM sync_checkpoints "
                "WHERE tenant_id = ? AND filial_id = ? AND stream_name = ?",
                (self.tenant_id, filial_id, stream_name),
            ).fetchone()
            prior_cursor = str(row[0]) if row else "0"
            prior_completed = bool(row[1]) if row else False
            prior_gen = int(row[2]) if row else 1

            prior_manifest = {
                (str(r[0]), str(r[1])): Decimal(str(r[2]))
                for r in conn_read.execute(
                    "SELECT row_filial_id, deal_id, total_amount FROM source_manifest "
                    "WHERE tenant_id = ? AND filial_id = ? AND stream_name = ? "
                    "AND sync_generation = ?",
                    (self.tenant_id, filial_id, stream_name, prior_gen),
                ).fetchall()
            }
        finally:
            conn_read.close()

        # F50: When already at cursor == '-1' and NOT starting a new generation, verify against
        # persisted source_manifest & authorized scope rather than self-referential fact_orders.
        if prior_cursor == "-1" and not start_new_generation:
            report = self.reconcile(
                filial_id=filial_id,
                stream_name=stream_name,
                source_records=prior_manifest,
                existing_prior_records={},
                duplicate_source_ids=(),
                extraction_completed=prior_completed,
                mode=snapshot_mode,
                expected_cursor="-1",
                sync_generation=prior_gen,
                is_no_op_resume=True,
            )
            outcome = "no_op_resume" if report.reconciled else report.verification_status
            return SyncRunSummary(
                tenant_id=self.tenant_id,
                stream_name=stream_name,
                stream_scope_model="company_wide_multi_filial",
                requested_filial_id=filial_id,
                sync_generation=prior_gen,
                run_outcome=outcome,
                pages_fetched=0,
                rows_staged=0,
                rows_upserted=len(prior_manifest),
                final_cursor="-1",
                extraction_completed=prior_completed,
                storage_backend="sqlite_simulation",
                postgres_live_verified=False,
                reconciliation=report,
            )

        if start_new_generation and row:
            active_gen = prior_gen + 1
            cursor = "0"
            prior_baseline = prior_manifest if snapshot_mode == "incremental" else {}
        else:
            active_gen = prior_gen
            cursor = "0" if prior_cursor == "-1" else prior_cursor
            prior_baseline = prior_manifest

        pages = 0
        staged = 0
        extraction_completed = False
        cleared_for_full_gen = False
        seen_cursors: set[str] = set()
        seen_batch_keys: set[tuple[str, str]] = set()
        duplicate_ids: list[str] = []
        source_records: dict[tuple[str, str], Decimal] = {}

        sdk_cfg = SmartUpConfig.for_mock(
            tenant_id=self.tenant_id,
            filial_id=filial_id,
            allowed_filial_ids=self.allowed_filial_ids,
            strict_single_branch=self.strict_single_branch,
            require_known_quota=False,
            max_requests=max_pages + 5,
        )
        sdk_reg = OperationRegistry(self.catalog)
        sdk_policy = ExecutionPolicyEngine(sdk_cfg)
        with SmartUpClient.from_mock(
            self.transport, config=sdk_cfg, registry=sdk_reg
        ) as sdk_client:
            for _page_idx in range(max_pages):
                if cursor in seen_cursors:
                    raise RuntimeError(f"Cursor cycle detected at cursor='{cursor}'")
                seen_cursors.add(cursor)

                try:
                    page_res = sdk_client.execute_read(
                        op.id,
                        payload={},
                        max_pages=1,
                        page_size=page_limit,
                        start_cursor=cursor,
                    )
                except OrganizationScopeError as exc:
                    raise PermissionError(
                        "Organization isolation / sibling branch violation detected in "
                        "v2_order_list stream"
                    ) from exc
                except PaginationError as exc:
                    raise RuntimeError(
                        f"Cursor cycle / pagination integrity failure: {exc.message}"
                    ) from exc
                except ResponseValidationError as exc:
                    raise ValueError(f"Invalid response envelope: {exc.message}") from exc
                except SmartUpError as exc:
                    if exc.http_status is not None and exc.http_status != 200:
                        raise RuntimeError(f"v2_order_list HTTP {exc.http_status}") from exc
                    raise RuntimeError(exc.message) from exc

                pages += 1
                data_rows = list(page_res.raw_rows)
                sdk_policy.evaluate_response_org_scope(op, data_rows)

                next_cursor = str(page_res.pagination.next_cursor or "-1")
                if next_cursor not in ("", "-1") and next_cursor in seen_cursors:
                    raise RuntimeError(f"Cursor cycle detected pointing back to '{next_cursor}'")
                is_last_page = next_cursor in ("", "-1")

                conn = self._connect()
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    if start_new_generation and not cleared_for_full_gen:
                        if snapshot_mode == "full":
                            if self.strict_single_branch:
                                conn.execute(
                                    "DELETE FROM fact_orders "
                                    "WHERE tenant_id = ? AND filial_id = ?",
                                    (self.tenant_id, filial_id),
                                )
                            else:
                                conn.execute(
                                    "DELETE FROM fact_orders "
                                    "WHERE tenant_id = ? "
                                    "AND filial_id IN (SELECT value FROM json_each(?))",
                                    (self.tenant_id, json.dumps(sorted(self.allowed_filial_ids))),
                                )
                        elif prior_baseline:
                            conn.executemany(
                                "INSERT OR REPLACE INTO source_manifest"
                                "(tenant_id, filial_id, stream_name, sync_generation, "
                                "row_filial_id, deal_id, total_amount) "
                                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                                [
                                    (
                                        self.tenant_id,
                                        filial_id,
                                        stream_name,
                                        active_gen,
                                        rf,
                                        did,
                                        format(val, "f"),
                                    )
                                    for (rf, did), val in prior_baseline.items()
                                ],
                            )
                        cleared_for_full_gen = True

                    for item in data_rows:
                        row_filial = str(item["filial_id"])
                        deal_id = str(item["deal_id"])
                        amt = normalize_decimal_value(
                            item.get("total_amount", "0"),
                            field_name="total_amount",
                        )
                        key = (row_filial, deal_id)
                        if key in seen_batch_keys:
                            duplicate_ids.append(f"{row_filial}:{deal_id}")
                        else:
                            seen_batch_keys.add(key)
                        source_records[key] = amt

                        conn.execute(
                            "INSERT INTO raw_staging"
                            "(run_id, tenant_id, filial_id, stream_name, entity_id, payload) "
                            "VALUES (?, ?, ?, ?, ?, ?)",
                            (
                                run_id,
                                self.tenant_id,
                                row_filial,
                                stream_name,
                                deal_id,
                                json.dumps(item),
                            ),
                        )
                        staged += 1
                        if fail_after_stage:
                            raise RuntimeError("Simulated mid-transaction failure before commit")

                        conn.execute(
                            """
                            INSERT INTO source_manifest(
                                tenant_id, filial_id, stream_name, sync_generation,
                                row_filial_id, deal_id, total_amount
                            ) VALUES (?, ?, ?, ?, ?, ?, ?)
                            ON CONFLICT(
                                tenant_id, filial_id, stream_name,
                                sync_generation, row_filial_id, deal_id
                            ) DO UPDATE SET
                                total_amount = excluded.total_amount
                            """,
                            (
                                self.tenant_id,
                                filial_id,
                                stream_name,
                                active_gen,
                                row_filial,
                                deal_id,
                                format(amt, "f"),
                            ),
                        )

                        # Preserve genuine row_filial ownership rather than overwriting branch IDs.
                        conn.execute(
                            """
                            INSERT INTO fact_orders(
                                tenant_id, filial_id, deal_id, external_id, deal_time,
                                status, total_amount
                            ) VALUES (?, ?, ?, ?, ?, ?, ?)
                            ON CONFLICT(tenant_id, filial_id, deal_id) DO UPDATE SET
                                external_id = excluded.external_id,
                                deal_time = excluded.deal_time,
                                status = excluded.status,
                                total_amount = excluded.total_amount
                            """,
                            (
                                self.tenant_id,
                                row_filial,
                                deal_id,
                                str(item.get("external_id", "")),
                                str(item.get("deal_time", "")),
                                str(item.get("status", "")),
                                format(amt, "f"),
                            ),
                        )

                    conn.execute(
                        """
                        INSERT INTO sync_checkpoints(
                            tenant_id, filial_id, stream_name, next_cursor,
                            extraction_completed, sync_generation, authorized_filials_digest
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(tenant_id, filial_id, stream_name) DO UPDATE SET
                            next_cursor = excluded.next_cursor,
                            extraction_completed = excluded.extraction_completed,
                            sync_generation = excluded.sync_generation,
                            authorized_filials_digest = excluded.authorized_filials_digest
                        """,
                        (
                            self.tenant_id,
                            filial_id,
                            stream_name,
                            next_cursor,
                            1 if is_last_page else 0,
                            active_gen,
                            scope_digest,
                        ),
                    )
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise
                finally:
                    conn.close()

                cursor = next_cursor
                if is_last_page:
                    extraction_completed = True
                    break

        reconciliation = self.reconcile(
            filial_id=filial_id,
            stream_name=stream_name,
            source_records=source_records,
            existing_prior_records=prior_baseline,
            duplicate_source_ids=tuple(duplicate_ids),
            extraction_completed=extraction_completed,
            mode=snapshot_mode,
            expected_cursor=cursor,
            sync_generation=active_gen,
            is_no_op_resume=False,
        )
        outcome = (
            "newly_verified" if reconciliation.reconciled else reconciliation.verification_status
        )
        return SyncRunSummary(
            tenant_id=self.tenant_id,
            stream_name=stream_name,
            stream_scope_model="company_wide_multi_filial",
            requested_filial_id=filial_id,
            sync_generation=active_gen,
            run_outcome=outcome,
            pages_fetched=pages,
            rows_staged=staged,
            rows_upserted=len(source_records),
            final_cursor=cursor,
            extraction_completed=extraction_completed,
            storage_backend="sqlite_simulation",
            postgres_live_verified=False,
            reconciliation=reconciliation,
        )

    def reconcile(
        self,
        *,
        filial_id: str,
        stream_name: str,
        source_records: dict[tuple[str, str], Decimal],
        existing_prior_records: dict[tuple[str, str], Decimal],
        duplicate_source_ids: tuple[str, ...],
        extraction_completed: bool,
        mode: str,
        expected_cursor: str,
        sync_generation: int = 1,
        is_no_op_resume: bool = False,
    ) -> ReconciliationReport:
        """Verify exact identity, Decimal sums, duplicates, checkpoint, and authorized scope."""
        expected_scope_digest = self._scope_digest()
        conn = self._connect()
        try:
            target_scope = (
                conn.execute(
                    "SELECT filial_id, deal_id, total_amount FROM fact_orders WHERE tenant_id = ?",
                    (self.tenant_id,),
                ).fetchall()
                if not self.strict_single_branch
                else conn.execute(
                    "SELECT filial_id, deal_id, total_amount FROM fact_orders "
                    "WHERE tenant_id = ? AND filial_id = ?",
                    (self.tenant_id, filial_id),
                ).fetchall()
            )
            cp = conn.execute(
                "SELECT next_cursor, extraction_completed, sync_generation, "
                "authorized_filials_digest FROM sync_checkpoints "
                "WHERE tenant_id = ? AND filial_id = ? AND stream_name = ?",
                (self.tenant_id, filial_id, stream_name),
            ).fetchone()
        finally:
            conn.close()

        target_records = {(str(r[0]), str(r[1])): Decimal(str(r[2])) for r in target_scope}
        if mode == "full":
            expected_records = dict(source_records)
        else:
            expected_records = {**existing_prior_records, **source_records}

        missing = tuple(
            f"{fid}:{did}" for fid, did in sorted(set(expected_records) - set(target_records))
        )
        excess = tuple(
            f"{fid}:{did}" for fid, did in sorted(set(target_records) - set(expected_records))
        )
        mismatched = tuple(
            f"{fid}:{did}"
            for (fid, did) in sorted(set(expected_records) & set(target_records))
            if expected_records[(fid, did)] != target_records[(fid, did)]
        )
        expected_total = sum(expected_records.values(), Decimal("0"))
        actual_total = sum(target_records.values(), Decimal("0"))
        checkpoint_ok = bool(
            cp
            and str(cp[0]) == expected_cursor
            and int(cp[2]) == sync_generation
            and (not is_no_op_resume or bool(cp[1]))
        )
        scope_ok = bool(cp and str(cp[3]) == expected_scope_digest)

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
        if expected_total != actual_total:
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

        return ReconciliationReport(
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
            expected_total_amount=expected_total,
            actual_total_amount=actual_total,
            reasons=tuple(reasons),
        )


def main(argv: list[str] | None = None) -> int:
    """Run an offline synthetic PostgreSQL ETL & reconciliation simulation."""
    import argparse
    import tempfile

    parser = argparse.ArgumentParser(
        description="SmartUp PostgreSQL Sync Simulator (Offline Mock-Backed)"
    )
    parser.add_argument("--db-path", type=Path, default=None, help="SQLite simulation DB path")
    parser.add_argument("--filial-id", default="SYNTH_101", help="Synthetic filial_id")
    parser.add_argument("--tenant-id", default="synth_tenant", help="Synthetic tenant_id")
    args = parser.parse_args(argv)

    def _demo_handler(request: httpx.Request) -> httpx.Response:
        cur = request.headers.get("cursor", "0")
        if cur == "0":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "filial_id": args.filial_id,
                            "deal_id": "5001",
                            "external_id": "SYNTH-001",
                            "deal_time": "14.12.2026 10:00:00",
                            "status": "B#N",
                            "total_amount": "12500.50",
                        }
                    ],
                    "meta": {"next_cursor": "-1"},
                },
            )
        return httpx.Response(200, json={"data": [], "meta": {"next_cursor": "-1"}})

    with tempfile.TemporaryDirectory() as tmp_dir:
        db = args.db_path or (Path(tmp_dir) / "postgres_sync_demo.db")
        sim = PostgresSyncSimulator(
            db,
            httpx.MockTransport(_demo_handler),
            allowed_filial_ids={args.filial_id},
            tenant_id=args.tenant_id,
        )
        summary = sim.sync_orders_stream(filial_id=args.filial_id)
        print(
            json.dumps(
                {
                    "tenant_id": summary.tenant_id,
                    "requested_filial_id": summary.requested_filial_id,
                    "storage_backend": summary.storage_backend,
                    "postgres_live_verified": summary.postgres_live_verified,
                    "rows_upserted": summary.rows_upserted,
                    "reconciled": summary.reconciliation.reconciled,
                    "actual_total_amount": format(summary.reconciliation.actual_total_amount, "f"),
                },
                indent=2,
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

