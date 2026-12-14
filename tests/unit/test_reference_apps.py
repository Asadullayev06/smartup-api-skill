"""Unit and integration-simulation tests for the three mock-backed reference apps."""

from __future__ import annotations

import sqlite3
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from smartup.apps.api_explorer import ApiExplorerApp
from smartup.apps.postgres_sync import (
    POSTGRES_DDL,
    POSTGRES_UPSERT_ORDER_SQL,
    PostgresSyncSimulator,
)
from smartup.apps.price_monitor import PriceMonitorApp

ROOT = Path(__file__).resolve().parents[2]


def test_app_a_api_explorer_search_inspect_and_synthetic_request() -> None:
    app = ApiExplorerApp.from_repo(ROOT)

    ru_hits = app.search(query="цена", risk="read")
    assert any(h["id"] in ("price_type", "product_price") for h in ru_hits)

    detail = app.inspect("order_export")
    assert detail["id"] == "order_export"
    assert detail["enabled"] is False
    assert any(r["id"] == "order_import" for r in detail["related_details"])

    req = app.generate_synthetic_request("product_photo_import")
    assert req["valid"] is True
    assert req["execution_disabled"] is True

    with pytest.raises(ValueError, match="unsupported"):
        app.generate_synthetic_request("staff_export")


def test_app_b_price_monitor_detects_decimal_deltas_and_rejects_live_transport(
    tmp_path: Path,
) -> None:
    with pytest.raises(TypeError, match="MockTransport"):
        PriceMonitorApp(tmp_path / "bad.db", httpx.HTTPTransport())  # type: ignore[arg-type]

    run_phase = {"step": 1}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("inventory$list"):
            if request.headers["cursor"] == "0":
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "product_id": "10",
                                "code": "00042",
                                "name": "Cola 1L",
                                "inventory_kind": "G",
                            }
                        ],
                        "meta": {"next_cursor": "10"},
                    },
                )
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "product_id": "11",
                            "code": "00099",
                            "name": "Water 0.5L",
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
        if request.url.path.endswith("product_price$export"):
            price_cola = "12500.50" if run_phase["step"] == 1 else "13000.75"
            return httpx.Response(
                200,
                json={
                    "inventory": [
                        {
                            "product_code": "00042",
                            "prices": [{"price_type_code": "001", "price": price_cola}],
                        },
                        {
                            "product_code": "00099",
                            "prices": [{"price_type_code": "001", "price": "4000.00"}],
                        },
                    ],
                    "limits": {"has_limit": "N", "limit_quant": "", "left_limit_quant": ""},
                },
            )
        return httpx.Response(404, json={"error": "unexpected"})

    app = PriceMonitorApp(tmp_path / "prices.db", httpx.MockTransport(handler))
    synced = app.sync_catalog_products(filial_id="SYNTH_ORG")
    assert synced == 2

    ev1 = app.capture_prices(run_id="run-1", filial_id="SYNTH_ORG")
    assert len(ev1) == 2
    assert all(e.change_kind == "added" for e in ev1)

    run_phase["step"] = 2
    ev2 = app.capture_prices(run_id="run-2", filial_id="SYNTH_ORG")
    assert len(ev2) == 1
    assert ev2[0].product_code == "00042"
    assert ev2[0].price_type_code == "001"
    assert ev2[0].old_price == Decimal("12500.50")
    assert ev2[0].new_price == Decimal("13000.75")
    assert ev2[0].change_kind == "increased"

    md = app.render_markdown_report(ev2)
    assert "| `001` | `00042` | Cola 1L | 12500.50 | 13000.75 | 500.25 | increased |" in md


def test_app_c_postgres_sync_idempotency_rollback_and_org_isolation(tmp_path: Path) -> None:
    assert "PRIMARY KEY (filial_id, deal_id)" in POSTGRES_DDL
    assert "NUMERIC(18, 4)" in POSTGRES_DDL
    assert "ON CONFLICT (filial_id, deal_id) DO UPDATE" in POSTGRES_UPSERT_ORDER_SQL

    with pytest.raises(TypeError, match="MockTransport"):
        PostgresSyncSimulator(
            tmp_path / "bad.db",
            httpx.HTTPTransport(),  # type: ignore[arg-type]
            allowed_filial_ids={"101"},
        )

    def handler_ok(request: httpx.Request) -> httpx.Response:
        cur = request.headers["cursor"]
        if cur == "0":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "filial_id": "101",
                            "deal_id": "5001",
                            "external_id": "EXT-1",
                            "deal_time": "14.12.2026 10:00:00",
                            "status": "A",
                            "total_amount": "1500.25",
                        }
                    ],
                    "meta": {"next_cursor": "5001"},
                },
            )
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "filial_id": "101",
                        "deal_id": "5002",
                        "external_id": "EXT-2",
                        "deal_time": "14.12.2026 11:00:00",
                        "status": "B#N",
                        "total_amount": "250.75",
                    }
                ],
                "meta": {"next_cursor": "-1"},
            },
        )

    # 1. Simulate mid-transaction failure leaves zero committed rows/checkpoints
    db_rollback = tmp_path / "rollback.db"
    sim_fail = PostgresSyncSimulator(
        db_rollback, httpx.MockTransport(handler_ok), allowed_filial_ids={"101"}
    )
    with pytest.raises(RuntimeError, match="mid-transaction failure"):
        sim_fail.sync_orders_stream(filial_id="101", fail_after_stage=True)
    with sqlite3.connect(db_rollback) as conn:
        assert conn.execute("SELECT COUNT(*) FROM fact_orders").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM sync_checkpoints").fetchone()[0] == 0

    # 2. Successful 2-page sync + reconciliation + idempotent second call
    db_ok = tmp_path / "sync.db"
    sim = PostgresSyncSimulator(db_ok, httpx.MockTransport(handler_ok), allowed_filial_ids={"101"})
    summary = sim.sync_orders_stream(filial_id="101")
    assert summary.pages_fetched == 2
    assert summary.rows_staged == 2
    assert summary.rows_upserted == 2
    assert summary.final_cursor == "-1"
    assert summary.reconciled_count_matches is True
    assert summary.source_total_amount == Decimal("1751.00")
    assert summary.target_total_amount == Decimal("1751.00")

    resumed = sim.sync_orders_stream(filial_id="101")
    assert resumed.pages_fetched == 0
    assert resumed.rows_upserted == 2
    assert resumed.target_total_amount == Decimal("1751.00")

    # 3. Fail closed if v2_order_list leaks a different branch row
    def handler_leak(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "filial_id": "999",
                        "deal_id": "9001",
                        "status": "B#N",
                        "total_amount": "999.00",
                    }
                ],
                "meta": {"next_cursor": "-1"},
            },
        )

    sim_leak = PostgresSyncSimulator(
        tmp_path / "leak.db",
        httpx.MockTransport(handler_leak),
        allowed_filial_ids={"101"},
    )
    with pytest.raises(PermissionError, match="Organization isolation violation"):
        sim_leak.sync_orders_stream(filial_id="101")
