"""Reference Application B: Offline Mock-Backed Product & Price Monitor (F44).

Enforces (tenant_id, filial_id) table partitioning, completeness tracking across
products/price_types/product_prices, currency-aware duplicate detection, and strict
protection against misclassifying missing/incomplete records as removed prices.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

from smartup.catalog import load_catalog
from smartup.contracts import normalize_decimal_value
from smartup.models import CatalogDocument
from smartup.sdk.client import SmartUpClient
from smartup.sdk.config import SmartUpConfig
from smartup.sdk.errors import (
    OrganizationScopeError,
    QuotaExceededError,
    ResponseValidationError,
    SmartUpError,
)
from smartup.sdk.registry import OperationRegistry


@dataclass(frozen=True)
class PriceChangeEvent:
    """Detected Decimal price delta between complete snapshots."""

    tenant_id: str
    filial_id: str
    price_type_code: str
    product_code: str
    currency_code: str
    product_name: str
    old_price: Decimal | None
    new_price: Decimal | None
    change_kind: str


@dataclass(frozen=True)
class PriceMonitorRunResult:
    """Completeness-aware snapshot capture summary (F44)."""

    run_id: str
    tenant_id: str
    filial_id: str
    snapshot_complete: bool
    products_sync_complete: bool
    price_types_complete: bool
    product_prices_complete: bool
    captured_price_count: int
    duplicate_price_keys: tuple[str, ...]
    missing_price_types: tuple[str, ...]
    events: tuple[PriceChangeEvent, ...]
    warnings: tuple[str, ...]


class PriceMonitorApp:
    """Synthetic product & price monitor backed by SQLite + MockTransport."""

    def __init__(
        self,
        db_path: Path,
        transport: httpx.MockTransport,
        *,
        tenant_id: str = "default_tenant",
        catalog: CatalogDocument | None = None,
    ) -> None:
        if not isinstance(transport, httpx.MockTransport):
            raise TypeError(
                "PriceMonitorApp requires httpx.MockTransport; "
                "live network execution is suspended."
            )
        if not tenant_id.strip():
            raise ValueError("tenant_id must be non-empty")
        self.db_path = db_path
        self.transport = transport
        self.tenant_id = tenant_id
        self.catalog = catalog or load_catalog()
        self._ops = {op.id: op for op in self.catalog.operations}
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=5.0, isolation_level=None)
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn

    def _init_db(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS products (
                    tenant_id TEXT NOT NULL,
                    filial_id TEXT NOT NULL,
                    product_id TEXT NOT NULL,
                    code TEXT NOT NULL,
                    name TEXT NOT NULL,
                    inventory_kind TEXT,
                    PRIMARY KEY (tenant_id, filial_id, product_id)
                );
                CREATE TABLE IF NOT EXISTS product_sync_runs (
                    tenant_id TEXT NOT NULL,
                    filial_id TEXT NOT NULL,
                    complete INTEGER NOT NULL,
                    product_count INTEGER NOT NULL,
                    PRIMARY KEY (tenant_id, filial_id)
                );
                CREATE TABLE IF NOT EXISTS price_runs (
                    tenant_id TEXT NOT NULL,
                    filial_id TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    snapshot_complete INTEGER NOT NULL,
                    observed_price_types TEXT NOT NULL,
                    UNIQUE (tenant_id, filial_id, run_id)
                );
                CREATE TABLE IF NOT EXISTS price_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    tenant_id TEXT NOT NULL,
                    filial_id TEXT NOT NULL,
                    price_type_code TEXT NOT NULL,
                    product_code TEXT NOT NULL,
                    currency_code TEXT NOT NULL,
                    price_text TEXT NOT NULL
                );
                """
            )
        finally:
            conn.close()

    def _post_mock(
        self,
        operation_id: str,
        *,
        filial_id: str,
        payload: dict[str, Any],
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        op = self._ops[operation_id]
        cfg = SmartUpConfig.for_mock(
            tenant_id=self.tenant_id,
            filial_id=filial_id,
            strict_single_branch=True,
            require_known_quota=False,
        )
        reg = OperationRegistry(self.catalog)
        client = SmartUpClient.from_mock(self.transport, config=cfg, registry=reg)
        try:
            with client:
                res = client.execute_read(
                    operation_id,
                    payload=payload,
                    max_pages=1,
                    extra_headers=dict(headers or {}),
                )
        except OrganizationScopeError as exc:
            raise PermissionError(
                f"Organization isolation mismatch in {operation_id} row"
            ) from exc
        except ResponseValidationError as exc:
            raise ValueError(f"{operation_id} contract validation failed: {exc.message}") from exc
        except QuotaExceededError as exc:
            raise RuntimeError(f"{operation_id} returned HTTP {exc.http_status or 429}") from exc
        except SmartUpError as exc:
            if exc.http_status is not None and exc.http_status != 200:
                raise RuntimeError(f"{operation_id} returned HTTP {exc.http_status}") from exc
            raise ValueError(f"{operation_id} contract validation failed: {exc.message}") from exc

        envelope = dict(res.pages_envelopes[0]) if res.pages_envelopes else {}
        pk = op.response_schema.primary_collection_key
        if pk is not None:
            envelope[pk] = list(res.raw_rows)
        return envelope

    def sync_catalog_products(
        self, *, filial_id: str, max_pages: int = 20
    ) -> tuple[int, bool]:
        """Sync org-scoped products via v2_inventory_list and return (count, complete)."""
        cursor = "0"
        seen_cursors: set[str] = set()
        count = 0
        complete = False
        rows_to_write: list[tuple[str, str, str, str, str, str]] = []

        for _ in range(max_pages):
            if cursor in seen_cursors:
                raise RuntimeError(f"Cursor cycle detected in v2_inventory_list at '{cursor}'")
            seen_cursors.add(cursor)
            page = self._post_mock(
                "v2_inventory_list",
                filial_id=filial_id,
                payload={},
                headers={"cursor": cursor, "limit": "50"},
            )
            for row in page.get("data", []):
                pid = str(row["product_id"])
                code = str(row.get("code", pid))
                name = str(row.get("name", f"SKU-{code}"))
                kind = str(row.get("inventory_kind", ""))
                rows_to_write.append((self.tenant_id, filial_id, pid, code, name, kind))
                count += 1
            next_cur = str((page.get("meta") or {}).get("next_cursor", "-1"))
            if next_cur in ("", "-1"):
                complete = True
                break
            cursor = next_cur

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.executemany(
                """
                INSERT INTO products(
                    tenant_id, filial_id, product_id, code, name, inventory_kind
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(tenant_id, filial_id, product_id) DO UPDATE SET
                    code = excluded.code,
                    name = excluded.name,
                    inventory_kind = excluded.inventory_kind
                """,
                rows_to_write,
            )
            conn.execute(
                """
                INSERT INTO product_sync_runs(tenant_id, filial_id, complete, product_count)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(tenant_id, filial_id) DO UPDATE SET
                    complete = excluded.complete,
                    product_count = excluded.product_count
                """,
                (self.tenant_id, filial_id, 1 if complete else 0, count),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return count, complete

    def capture_prices(
        self,
        *,
        run_id: str,
        filial_id: str,
        max_price_type_pages: int = 10,
        products_sync_complete: bool | None = None,
        expected_price_type_codes: set[str] | frozenset[str] | None = None,
        allow_empty_snapshot: bool = False,
        require_unique_run_id: bool = True,
    ) -> PriceMonitorRunResult:
        """Capture currency- and branch-scoped prices with strict F49 completeness checks."""
        if not run_id.strip():
            raise ValueError("run_id must be non-empty")

        # 1. Paginate price_type completely using offset-limit and verify declared total count
        price_types: dict[str, str] = {}
        price_types_complete = False
        declared_pt_total: int | None = None
        offset = 0
        limit = 10
        for _ in range(max_price_type_pages):
            pt_page = self._post_mock(
                "price_type",
                filial_id=filial_id,
                payload={"limit": limit, "offset": offset},
            )
            if pt_page.get("count") not in (None, ""):
                declared_pt_total = int(
                    normalize_decimal_value(pt_page["count"], field_name="count")
                )
            pt_rows = pt_page.get("data", [])
            for pt in pt_rows:
                price_types[str(pt["code"])] = str(pt.get("name", pt["code"]))
            if len(pt_rows) < limit:
                price_types_complete = True
                break
            offset += limit

        if declared_pt_total is not None and len(price_types) < declared_pt_total:
            price_types_complete = False

        # 2. Fetch product_price ({inventory[]} quirk) and validate quota, currency, and rows
        pp_page = self._post_mock(
            "product_price",
            filial_id=filial_id,
            payload={"price_type_codes": sorted(price_types)} if price_types else {},
        )
        inv_rows = pp_page.get("inventory", [])
        limits_obj = pp_page.get("limits")
        quota_halted = False
        quota_unknown = False
        if not isinstance(limits_obj, dict):
            quota_unknown = True
        else:
            has_limit = str(limits_obj.get("has_limit", "")).upper()
            if has_limit not in ("Y", "N"):
                quota_unknown = True
            elif has_limit == "Y":
                raw_left = limits_obj.get("left_limit_quant")
                if raw_left in (None, "") or (
                    normalize_decimal_value(raw_left, field_name="left_limit_quant") <= 0
                ):
                    quota_halted = True

        current_rows: dict[tuple[str, str, str], Decimal] = {}
        duplicate_keys: list[str] = []
        observed_pt_codes: set[str] = set()
        missing_currency_count = 0
        for item in inv_rows:
            if not isinstance(item, dict):
                raise ValueError("product_price.inventory element must be an object")
            row_filial = item.get("filial_id") or item.get("filial_code")
            if row_filial is not None and str(row_filial) != filial_id:
                raise PermissionError("Organization isolation mismatch in product_price row")
            p_code = str(item.get("product_code") or "")
            if not p_code:
                raise ValueError("product_price item missing product_code")
            for p_entry in item.get("prices", []):
                pt_code = str(p_entry.get("price_type_code") or "")
                if not pt_code:
                    raise ValueError("price entry missing price_type_code")
                curr_raw = p_entry.get("currency_code") or p_entry.get("currency")
                if not curr_raw or not str(curr_raw).strip():
                    curr = "UNKNOWN_CURRENCY"
                    missing_currency_count += 1
                else:
                    curr = str(curr_raw).strip()
                observed_pt_codes.add(pt_code)
                price_dec = normalize_decimal_value(p_entry.get("price"), field_name="price")
                k = (pt_code, p_code, curr)
                if k in current_rows:
                    duplicate_keys.append(f"{pt_code}:{p_code}:{curr}")
                current_rows[k] = price_dec

        expected_pt_set = set(price_types) | set(expected_price_type_codes or ())
        missing_pt = tuple(sorted(expected_pt_set - observed_pt_codes))
        empty_export = len(inv_rows) == 0 or len(current_rows) == 0 or len(price_types) == 0
        empty_blocked = empty_export and not allow_empty_snapshot
        product_prices_complete = (
            not quota_halted
            and not quota_unknown
            and missing_currency_count == 0
            and not empty_blocked
        )

        events: list[PriceChangeEvent] = []
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            if require_unique_run_id:
                dup_run = conn.execute(
                    "SELECT 1 FROM price_runs WHERE tenant_id = ? AND filial_id = ? AND run_id = ?",
                    (self.tenant_id, filial_id, run_id),
                ).fetchone()
                if dup_run:
                    raise ValueError(f"Duplicate run_id '{run_id}' for filial '{filial_id}'")

            ps_row = conn.execute(
                "SELECT complete FROM product_sync_runs WHERE tenant_id = ? AND filial_id = ?",
                (self.tenant_id, filial_id),
            ).fetchone()
            persisted_products_ok = bool(ps_row and ps_row[0] == 1)
            effective_products_complete = persisted_products_ok and (
                products_sync_complete is not False
            )

            snapshot_complete = bool(
                effective_products_complete
                and price_types_complete
                and product_prices_complete
                and not missing_pt
                and not duplicate_keys
            )

            warnings: list[str] = []
            if not persisted_products_ok:
                warnings.append(
                    "Product catalog sync missing or incomplete in DB; completeness denied."
                )
            elif products_sync_complete is False:
                warnings.append("Product catalog sync incomplete; removals suppressed.")
            if not price_types_complete:
                warnings.append("Price type pagination incomplete.")
            if quota_halted:
                warnings.append("Quota floor/exhaustion triggered on product_price.")
            if quota_unknown:
                warnings.append("Quota state unknown (missing/invalid limits object).")
            if empty_blocked:
                warnings.append(
                    "Empty price or price_type export is inconclusive without authoritative "
                    "empty-catalog evidence."
                )
            if missing_currency_count > 0:
                warnings.append(
                    f"Missing currency_code on {missing_currency_count} row(s); UZS not assumed."
                )
            if missing_pt:
                warnings.append(f"Missing price types in export: {list(missing_pt)}")
            if duplicate_keys:
                warnings.append(f"Duplicate price rows detected: {duplicate_keys}")

            # Use ONLY the most recent comparable COMPLETE snapshot as baseline.
            prev_row = conn.execute(
                "SELECT run_id FROM price_runs "
                "WHERE tenant_id = ? AND filial_id = ? AND snapshot_complete = 1 "
                "ORDER BY seq DESC LIMIT 1",
                (self.tenant_id, filial_id),
            ).fetchone()
            previous: dict[tuple[str, str, str], Decimal] = {}
            prev_complete = prev_row is not None
            if prev_row:
                for pt_c, pr_c, curr_c, p_txt in conn.execute(
                    "SELECT price_type_code, product_code, currency_code, price_text "
                    "FROM price_snapshots "
                    "WHERE tenant_id = ? AND filial_id = ? AND run_id = ?",
                    (self.tenant_id, filial_id, prev_row[0]),
                ):
                    previous[(str(pt_c), str(pr_c), str(curr_c))] = Decimal(str(p_txt))

            product_names = {
                str(r[0]): str(r[1])
                for r in conn.execute(
                    "SELECT code, name FROM products WHERE tenant_id = ? AND filial_id = ?",
                    (self.tenant_id, filial_id),
                ).fetchall()
            }

            conn.execute(
                "INSERT INTO price_runs(tenant_id, filial_id, run_id, snapshot_complete, "
                "observed_price_types) VALUES (?, ?, ?, ?, ?)",
                (
                    self.tenant_id,
                    filial_id,
                    run_id,
                    1 if snapshot_complete else 0,
                    ",".join(sorted(observed_pt_codes)),
                ),
            )
            conn.executemany(
                """
                INSERT INTO price_snapshots(
                    run_id, tenant_id, filial_id, price_type_code,
                    product_code, currency_code, price_text
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (run_id, self.tenant_id, filial_id, pt_c, pr_c, curr_c, format(val, "f"))
                    for (pt_c, pr_c, curr_c), val in sorted(current_rows.items())
                ],
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

        can_confirm_changes = snapshot_complete and (prev_complete or not previous)
        for pt_c, pr_c, curr_c in sorted(set(previous) | set(current_rows)):
            key = (pt_c, pr_c, curr_c)
            old_v = previous.get(key)
            new_v = current_rows.get(key)
            if old_v == new_v:
                continue
            if not can_confirm_changes:
                kind = (
                    "not_observed_incomplete_snapshot"
                    if new_v is None
                    else "unconfirmed_incomplete_snapshot"
                )
            elif old_v is None:
                kind = "added"
            elif new_v is None:
                kind = "removed"
            elif new_v > old_v:
                kind = "increased"
            else:
                kind = "decreased"

            events.append(
                PriceChangeEvent(
                    tenant_id=self.tenant_id,
                    filial_id=filial_id,
                    price_type_code=pt_c,
                    product_code=pr_c,
                    currency_code=curr_c,
                    product_name=product_names.get(pr_c, pr_c),
                    old_price=old_v,
                    new_price=new_v,
                    change_kind=kind,
                )
            )

        return PriceMonitorRunResult(
            run_id=run_id,
            tenant_id=self.tenant_id,
            filial_id=filial_id,
            snapshot_complete=snapshot_complete,
            products_sync_complete=effective_products_complete,
            price_types_complete=price_types_complete,
            product_prices_complete=product_prices_complete,
            captured_price_count=len(current_rows),
            duplicate_price_keys=tuple(duplicate_keys),
            missing_price_types=missing_pt,
            events=tuple(events),
            warnings=tuple(warnings),
        )

    def render_markdown_report(self, result: PriceMonitorRunResult) -> str:
        status_note = (
            "COMPLETE SNAPSHOT (mock-backed)"
            if result.snapshot_complete
            else "WARNING: INCOMPLETE/PARTIAL SNAPSHOT — removals NOT confirmed"
        )
        lines = [
            "# Synthetic Price Change Report",
            "",
            f"- **Run ID:** `{result.run_id}` | **Tenant/Filial:** "
            f"`{result.tenant_id}` / `{result.filial_id}`",
            f"- **Snapshot Status:** **{status_note}** (live SmartUp execution suspended)",
            f"- **Detected Events:** `{len(result.events)}`",
            "",
        ]
        if result.warnings:
            lines.append("> [!WARNING]")
            for w in result.warnings:
                lines.append(f"> - {w}")
            lines.append("")
        lines.extend(
            [
                "| Price Type | Currency | Product Code | Product Name | Old | New | Delta | "
                "Kind |",
                "| --- | --- | --- | --- | ---: | ---: | ---: | --- |",
            ]
        )
        for ev in result.events:
            old_s = format(ev.old_price, "f") if ev.old_price is not None else "—"
            new_s = format(ev.new_price, "f") if ev.new_price is not None else "—"
            delta = (
                format(ev.new_price - ev.old_price, "f")
                if (ev.old_price is not None and ev.new_price is not None)
                else "—"
            )
            lines.append(
                f"| `{ev.price_type_code}` | `{ev.currency_code}` | `{ev.product_code}` | "
                f"{ev.product_name} | {old_s} | {new_s} | {delta} | {ev.change_kind} |"
            )
        return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Run an offline synthetic Product & Price Monitor demonstration."""
    import argparse
    import tempfile

    parser = argparse.ArgumentParser(
        description="SmartUp Product & Price Monitor (Offline Mock-Backed)"
    )
    parser.add_argument("--db-path", type=Path, default=None, help="SQLite snapshot DB path")
    parser.add_argument("--filial-id", default="SYNTH_101", help="Synthetic filial_id")
    parser.add_argument("--tenant-id", default="synth_tenant", help="Synthetic tenant_id")
    args = parser.parse_args(argv)

    def _demo_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("inventory$list"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "product_id": "10",
                            "code": "00042",
                            "name": "Synthetic Cola 1L",
                            "inventory_kind": "G",
                        }
                    ],
                    "meta": {"next_cursor": "-1"},
                },
            )
        if request.url.path.endswith("price_type$export"):
            return httpx.Response(
                200,
                json={
                    "count": "1",
                    "data": [{"price_type_id": "1", "code": "001", "name": "Retail"}],
                },
            )
        return httpx.Response(
            200,
            json={
                "inventory": [
                    {
                        "product_code": "00042",
                        "prices": [
                            {
                                "price_type_code": "001",
                                "currency_code": "UZS",
                                "price": "12500.50",
                            }
                        ],
                    }
                ],
                "limits": {"has_limit": "N", "limit_quant": "", "left_limit_quant": ""},
            },
        )

    with tempfile.TemporaryDirectory() as tmp_dir:
        db = args.db_path or (Path(tmp_dir) / "price_monitor_demo.db")
        app = PriceMonitorApp(db, httpx.MockTransport(_demo_handler), tenant_id=args.tenant_id)
        _cnt, _products_ok = app.sync_catalog_products(filial_id=args.filial_id)
        result = app.capture_prices(run_id="demo-run-1", filial_id=args.filial_id)
        print(app.render_markdown_report(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

