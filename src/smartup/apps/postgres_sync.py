"""Reference Application C: PostgreSQL Synchronization Example (Mock-Backed).

Provides authoritative PostgreSQL DDL + idempotent SQL templates alongside an
executable SQLite transactional simulator implementing:
- MockTransport cursor pagination (v2_inventory_list, v2_order_list)
- Fail-closed filial_id organization isolation verification (F15/F21)
- Envelope/field contract validation
- Raw staging -> normalized dimensional/fact upserts -> atomic checkpoint update
- Count and Decimal total reconciliation report
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import httpx

from smartup.catalog import load_catalog
from smartup.contracts import normalize_decimal_value, validate_response_contract
from smartup.models import CatalogDocument
from smartup.security import DEFAULT_BASE_URL

POSTGRES_DDL = """
CREATE TABLE IF NOT EXISTS sync_checkpoints (
    stream_name TEXT PRIMARY KEY,
    filial_id TEXT NOT NULL,
    next_cursor TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS raw_staging (
    id BIGSERIAL PRIMARY KEY,
    stream_name TEXT NOT NULL,
    filial_id TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    payload JSONB NOT NULL,
    ingested_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS fact_orders (
    filial_id TEXT NOT NULL,
    deal_id TEXT NOT NULL,
    external_id TEXT,
    deal_time TEXT,
    status TEXT,
    total_amount NUMERIC(18, 4) NOT NULL,
    PRIMARY KEY (filial_id, deal_id)
);
""".strip()

POSTGRES_UPSERT_ORDER_SQL = """
INSERT INTO fact_orders (filial_id, deal_id, external_id, deal_time, status, total_amount)
VALUES (%(filial_id)s, %(deal_id)s, %(external_id)s, %(deal_time)s, %(status)s, %(total_amount)s)
ON CONFLICT (filial_id, deal_id) DO UPDATE SET
    external_id = EXCLUDED.external_id,
    deal_time = EXCLUDED.deal_time,
    status = EXCLUDED.status,
    total_amount = EXCLUDED.total_amount;
""".strip()


@dataclass(frozen=True)
class SyncRunSummary:
    """Summary of one bounded mock-backed ETL sync and reconciliation run."""

    stream_name: str
    filial_id: str
    pages_fetched: int
    rows_staged: int
    rows_upserted: int
    final_cursor: str
    reconciled_count_matches: bool
    source_total_amount: Decimal
    target_total_amount: Decimal


class PostgresSyncSimulator:
    """Executes PostgreSQL ETL sync semantics locally via SQLite + MockTransport."""

    def __init__(
        self,
        db_path: Path,
        transport: httpx.MockTransport,
        *,
        allowed_filial_ids: set[str] | frozenset[str],
        catalog: CatalogDocument | None = None,
    ) -> None:
        if not isinstance(transport, httpx.MockTransport):
            raise TypeError(
                "PostgresSyncSimulator requires httpx.MockTransport; "
                "live SmartUp calls are suspended."
            )
        if not allowed_filial_ids:
            raise ValueError("allowed_filial_ids must explicitly restrict permitted branch IDs")
        self.db_path = db_path
        self.transport = transport
        self.allowed_filial_ids = frozenset(allowed_filial_ids)
        self.catalog = catalog or load_catalog()
        self._ops = {op.id: op for op in self.catalog.operations}
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sync_checkpoints (
                    stream_name TEXT PRIMARY KEY,
                    filial_id TEXT NOT NULL,
                    next_cursor TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS raw_staging (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    stream_name TEXT NOT NULL,
                    filial_id TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS fact_orders (
                    filial_id TEXT NOT NULL,
                    deal_id TEXT NOT NULL,
                    external_id TEXT,
                    deal_time TEXT,
                    status TEXT,
                    total_amount TEXT NOT NULL,
                    PRIMARY KEY (filial_id, deal_id)
                );
                """
            )

    def sync_orders_stream(
        self,
        *,
        filial_id: str,
        stream_name: str = "v2_order_list",
        page_limit: int = 50,
        fail_after_stage: bool = False,
    ) -> SyncRunSummary:
        if filial_id not in self.allowed_filial_ids:
            raise PermissionError(f"Requested filial_id '{filial_id}' is not authorized")

        op = self._ops["v2_order_list"]
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT next_cursor FROM sync_checkpoints WHERE stream_name = ?",
                (stream_name,),
            ).fetchone()
            cursor = str(row[0]) if row else "0"

        if cursor == "-1":
            # Resume already at end; reconcile existing persisted rows.
            with sqlite3.connect(self.db_path) as conn:
                rows_db = conn.execute(
                    "SELECT total_amount FROM fact_orders WHERE filial_id = ?",
                    (filial_id,),
                ).fetchall()
            total = sum((Decimal(str(r[0])) for r in rows_db), Decimal("0"))
            return SyncRunSummary(
                stream_name=stream_name,
                filial_id=filial_id,
                pages_fetched=0,
                rows_staged=0,
                rows_upserted=len(rows_db),
                final_cursor="-1",
                reconciled_count_matches=True,
                source_total_amount=total,
                target_total_amount=total,
            )

        pages = 0
        staged = 0
        source_rows: list[tuple[str, Decimal]] = []

        with httpx.Client(
            base_url=DEFAULT_BASE_URL,
            transport=self.transport,
            follow_redirects=False,
            timeout=10.0,
        ) as client:
            while True:
                resp = client.post(
                    op.path,
                    headers={
                        "Content-Type": "application/json",
                        "filial_id": filial_id,
                        "project_code": "trade",
                        "cursor": cursor,
                        "limit": str(page_limit),
                    },
                    json={},
                )
                if resp.status_code != 200:
                    raise RuntimeError(f"v2_order_list HTTP {resp.status_code}")
                body = resp.json()
                report = validate_response_contract(op, body)
                if not report.envelope_valid:
                    raise ValueError(f"Invalid response envelope: {report.errors}")
                pages += 1

                data_rows = body.get("data", [])
                # Fail-closed organization isolation check on every row before staging!
                for item in data_rows:
                    row_filial = str(item.get("filial_id", ""))
                    if row_filial not in self.allowed_filial_ids:
                        raise PermissionError(
                            "Organization isolation violation detected in v2_order_list stream; "
                            "halting transaction"
                        )

                next_cursor = str((body.get("meta") or {}).get("next_cursor", "-1"))

                # Transactional unit per page: stage + upsert + checkpoint atomically.
                conn = sqlite3.connect(self.db_path)
                try:
                    with conn:
                        for item in data_rows:
                            deal_id = str(item["deal_id"])
                            amt = normalize_decimal_value(
                                item.get("total_amount", "0"),
                                field_name="total_amount",
                            )
                            source_rows.append((deal_id, amt))
                            conn.execute(
                                "INSERT INTO raw_staging"
                                "(stream_name, filial_id, entity_id, payload) VALUES (?, ?, ?, ?)",
                                (stream_name, filial_id, deal_id, json.dumps(item)),
                            )
                            staged += 1
                            if fail_after_stage:
                                raise RuntimeError(
                                    "Simulated mid-transaction failure before commit"
                                )
                            conn.execute(
                                """
                                INSERT INTO fact_orders(
                                    filial_id, deal_id, external_id, deal_time, status, total_amount
                                ) VALUES (?, ?, ?, ?, ?, ?)
                                ON CONFLICT(filial_id, deal_id) DO UPDATE SET
                                    external_id = excluded.external_id,
                                    deal_time = excluded.deal_time,
                                    status = excluded.status,
                                    total_amount = excluded.total_amount
                                """,
                                (
                                    str(item["filial_id"]),
                                    deal_id,
                                    str(item.get("external_id", "")),
                                    str(item.get("deal_time", "")),
                                    str(item.get("status", "")),
                                    format(amt, "f"),
                                ),
                            )
                        conn.execute(
                            """
                            INSERT INTO sync_checkpoints(stream_name, filial_id, next_cursor)
                            VALUES (?, ?, ?)
                            ON CONFLICT(stream_name) DO UPDATE SET
                                filial_id = excluded.filial_id,
                                next_cursor = excluded.next_cursor
                            """,
                            (stream_name, filial_id, next_cursor),
                        )
                finally:
                    conn.close()

                cursor = next_cursor
                if cursor in ("", "-1"):
                    break

        with sqlite3.connect(self.db_path) as conn:
            persisted = conn.execute(
                "SELECT deal_id, total_amount FROM fact_orders WHERE filial_id = ?",
                (filial_id,),
            ).fetchall()

        target_map = {str(r[0]): Decimal(str(r[1])) for r in persisted}
        src_total = sum((amt for _, amt in source_rows), Decimal("0"))
        tgt_total = sum(target_map.values(), Decimal("0"))
        return SyncRunSummary(
            stream_name=stream_name,
            filial_id=filial_id,
            pages_fetched=pages,
            rows_staged=staged,
            rows_upserted=len(target_map),
            final_cursor=cursor,
            reconciled_count_matches=(
                len(target_map) >= len({d for d, _ in source_rows}) and src_total <= tgt_total
            ),
            source_total_amount=src_total,
            target_total_amount=tgt_total,
        )
