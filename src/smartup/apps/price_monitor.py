"""Reference Application B: Offline Mock-Backed Product & Price Monitor.

Demonstrates catalog loading, Decimal price normalization, leading-zero code
preservation, local SQLite snapshot history, delta detection, and Markdown reporting.
Only executes against httpx.MockTransport (never live SmartUp).
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

from smartup.catalog import load_catalog
from smartup.contracts import normalize_decimal_value, validate_response_contract
from smartup.models import CatalogDocument
from smartup.security import DEFAULT_BASE_URL


@dataclass(frozen=True)
class PriceChangeEvent:
    """Detected Decimal price delta between snapshots."""

    filial_id: str
    price_type_code: str
    product_code: str
    product_name: str
    old_price: Decimal | None
    new_price: Decimal | None
    change_kind: str


class PriceMonitorApp:
    """Synthetic product catalog & price change detector backed by SQLite + MockTransport."""

    def __init__(
        self,
        db_path: Path,
        transport: httpx.MockTransport,
        catalog: CatalogDocument | None = None,
    ) -> None:
        if not isinstance(transport, httpx.MockTransport):
            raise TypeError(
                "PriceMonitorApp requires httpx.MockTransport; live network execution is suspended."
            )
        self.db_path = db_path
        self.transport = transport
        self.catalog = catalog or load_catalog()
        self._ops = {op.id: op for op in self.catalog.operations}
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS products (
                    product_id TEXT PRIMARY KEY,
                    code TEXT NOT NULL,
                    name TEXT NOT NULL,
                    inventory_kind TEXT
                );
                CREATE TABLE IF NOT EXISTS price_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    filial_id TEXT NOT NULL,
                    price_type_code TEXT NOT NULL,
                    product_code TEXT NOT NULL,
                    price_text TEXT NOT NULL
                );
                """
            )

    def _post_mock(
        self,
        operation_id: str,
        *,
        filial_id: str,
        payload: dict[str, Any],
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        op = self._ops[operation_id]
        req_headers = {
            "Content-Type": "application/json",
            "filial_id": filial_id,
            "project_code": op.required_authentication.headers.get("project_code", "trade"),
            **(headers or {}),
        }
        with httpx.Client(
            base_url=DEFAULT_BASE_URL,
            transport=self.transport,
            follow_redirects=False,
            timeout=10.0,
        ) as client:
            resp = client.post(op.path, headers=req_headers, json=payload)
        if resp.status_code != 200:
            raise RuntimeError(f"{operation_id} returned HTTP {resp.status_code}")
        data = resp.json()
        if not isinstance(data, dict):
            raise ValueError(f"{operation_id} returned non-object JSON")
        report = validate_response_contract(op, data)
        if not report.envelope_valid:
            raise ValueError(f"{operation_id} envelope validation failed: {report.errors}")
        return data

    def sync_catalog_products(self, *, filial_id: str) -> int:
        cursor = "0"
        count = 0
        with sqlite3.connect(self.db_path) as conn:
            while True:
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
                    conn.execute(
                        """
                        INSERT INTO products(product_id, code, name, inventory_kind)
                        VALUES (?, ?, ?, ?)
                        ON CONFLICT(product_id) DO UPDATE SET
                            code = excluded.code,
                            name = excluded.name,
                            inventory_kind = excluded.inventory_kind
                        """,
                        (pid, code, name, kind),
                    )
                    count += 1
                next_cur = str((page.get("meta") or {}).get("next_cursor", "-1"))
                if next_cur in ("", "-1"):
                    break
                cursor = next_cur
        return count

    def capture_prices(self, *, run_id: str, filial_id: str) -> list[PriceChangeEvent]:
        pt_page = self._post_mock(
            "price_type",
            filial_id=filial_id,
            payload={"limit": 10, "offset": 0},
        )
        price_types = {
            str(pt["code"]): str(pt.get("name", pt["code"])) for pt in pt_page.get("data", [])
        }

        pp_page = self._post_mock(
            "product_price",
            filial_id=filial_id,
            payload={"filial_code": filial_id},
        )
        # Keep note of documented {inventory[]} envelope quirk on product_price (API-D03).
        current_rows: dict[tuple[str, str], Decimal] = {}
        for item in pp_page.get("inventory", []):
            p_code = str(item["product_code"])
            for p_entry in item.get("prices", []):
                pt_code = str(p_entry["price_type_code"])
                if price_types and pt_code not in price_types:
                    continue
                price_dec = normalize_decimal_value(p_entry["price"], field_name="price")
                current_rows[(pt_code, p_code)] = price_dec

        events: list[PriceChangeEvent] = []
        with sqlite3.connect(self.db_path) as conn:
            prev_run = conn.execute(
                "SELECT run_id FROM price_snapshots "
                "WHERE filial_id = ? AND run_id != ? ORDER BY id DESC LIMIT 1",
                (filial_id, run_id),
            ).fetchone()
            previous: dict[tuple[str, str], Decimal] = {}
            if prev_run:
                for pt_c, pr_c, p_txt in conn.execute(
                    "SELECT price_type_code, product_code, price_text "
                    "FROM price_snapshots WHERE run_id = ? AND filial_id = ?",
                    (prev_run[0], filial_id),
                ):
                    previous[(str(pt_c), str(pr_c))] = Decimal(str(p_txt))

            product_names = {
                str(r[0]): str(r[1])
                for r in conn.execute("SELECT code, name FROM products").fetchall()
            }

            conn.executemany(
                """
                INSERT INTO price_snapshots(
                    run_id, filial_id, price_type_code, product_code, price_text
                ) VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (run_id, filial_id, pt_c, pr_c, format(val, "f"))
                    for (pt_c, pr_c), val in sorted(current_rows.items())
                ],
            )

            all_keys = sorted(set(previous) | set(current_rows))
            for key in all_keys:
                pt_c, pr_c = key
                old_v = previous.get(key)
                new_v = current_rows.get(key)
                if old_v == new_v:
                    continue
                kind = (
                    "added"
                    if old_v is None
                    else (
                        "removed"
                        if new_v is None
                        else ("increased" if new_v > old_v else "decreased")
                    )
                )
                events.append(
                    PriceChangeEvent(
                        filial_id=filial_id,
                        price_type_code=pt_c,
                        product_code=pr_c,
                        product_name=product_names.get(pr_c, pr_c),
                        old_price=old_v,
                        new_price=new_v,
                        change_kind=kind,
                    )
                )
        return events

    def render_markdown_report(self, events: list[PriceChangeEvent]) -> str:
        lines = [
            "# Synthetic Price Change Report",
            "",
            f"Detected `{len(events)}` price delta event(s) (live SmartUp execution suspended).",
            "",
            "| Price Type | Product Code | Product Name | Old Price | New Price | Delta | Kind |",
            "| --- | --- | --- | ---: | ---: | ---: | --- |",
        ]
        for ev in events:
            old_s = format(ev.old_price, "f") if ev.old_price is not None else "—"
            new_s = format(ev.new_price, "f") if ev.new_price is not None else "—"
            delta = (
                format(ev.new_price - ev.old_price, "f")
                if (ev.old_price is not None and ev.new_price is not None)
                else "—"
            )
            lines.append(
                f"| `{ev.price_type_code}` | `{ev.product_code}` | {ev.product_name} | "
                f"{old_s} | {new_s} | {delta} | {ev.change_kind} |"
            )
        return "\n".join(lines) + "\n"
