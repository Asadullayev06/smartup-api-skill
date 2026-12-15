"""Unit and integration-simulation tests for all three mock-backed reference apps (F42-F44)."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import threading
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


def test_app_b_price_monitor_org_isolation_currency_and_completeness_f44(
    tmp_path: Path,
) -> None:
    with pytest.raises(TypeError, match="MockTransport"):
        PriceMonitorApp(tmp_path / "bad.db", httpx.HTTPTransport())  # type: ignore[arg-type]

    state: dict[str, object] = {
        "step": 1,
        "partial_prices": False,
        "dup_price": False,
        "bad_decimal": False,
        "branch_leak": False,
        "partial_price_types": False,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        filial = request.headers["filial_id"]
        if request.url.path.endswith("inventory$list"):
            if request.headers["cursor"] == "0":
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "product_id": "10",
                                "code": "00042",
                                "name": f"Cola 1L ({filial})",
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
                            "name": f"Water 0.5L ({filial})",
                            "inventory_kind": "G",
                        }
                    ],
                    "meta": {"next_cursor": "-1"},
                },
            )
        if request.url.path.endswith("price_type$export"):
            if state["partial_price_types"]:
                rows = [
                    {"price_type_id": str(i), "code": f"{i:03d}", "name": f"PT {i}"}
                    for i in range(10)
                ]
                return httpx.Response(200, json={"count": "20", "data": rows})
            return httpx.Response(
                200,
                json={
                    "count": "2",
                    "data": [
                        {"price_type_id": "1", "code": "001", "name": "Retail"},
                        {"price_type_id": "2", "code": "002", "name": "Wholesale USD"},
                    ],
                },
            )
        if request.url.path.endswith("product_price$export"):
            if state["branch_leak"]:
                return httpx.Response(
                    200,
                    json={
                        "inventory": [
                            {
                                "filial_id": "OTHER_FILIAL",
                                "product_code": "00042",
                                "prices": [{"price_type_code": "001", "price": "100.00"}],
                            }
                        ]
                    },
                )
            if state["bad_decimal"]:
                return httpx.Response(
                    200,
                    json={
                        "inventory": [
                            {
                                "product_code": "00042",
                                "prices": [{"price_type_code": "001", "price": "not-a-number"}],
                            }
                        ]
                    },
                )
            price_cola = "12500.50" if state["step"] == 1 else "13000.75"
            items = [
                {
                    "product_code": "00042",
                    "prices": [
                        {"price_type_code": "001", "currency_code": "UZS", "price": price_cola},
                        {"price_type_code": "002", "currency_code": "USD", "price": "1.05"},
                    ],
                }
            ]
            if state["dup_price"]:
                items[0]["prices"].append(
                    {"price_type_code": "001", "currency_code": "UZS", "price": price_cola}
                )
            if not state["partial_prices"]:
                items.append(
                    {
                        "product_code": "00099",
                        "prices": [
                            {"price_type_code": "001", "currency_code": "UZS", "price": "4000.00"},
                            {"price_type_code": "002", "currency_code": "USD", "price": "0.32"},
                        ],
                    }
                )
            resp_body: dict[str, object] = {"inventory": items}
            if state["partial_prices"]:
                resp_body["limits"] = {
                    "has_limit": "Y",
                    "limit_quant": "100",
                    "left_limit_quant": "0",
                }
            else:
                resp_body["limits"] = {"has_limit": "N", "limit_quant": "", "left_limit_quant": ""}
            return httpx.Response(200, json=resp_body)
        return httpx.Response(404, json={"error": "unexpected"})

    db_file = tmp_path / "prices.db"
    app_a = PriceMonitorApp(db_file, httpx.MockTransport(handler), tenant_id="tenant_a")
    app_b = PriceMonitorApp(db_file, httpx.MockTransport(handler), tenant_id="tenant_b")

    cnt_a1, ok_a1 = app_a.sync_catalog_products(filial_id="101")
    cnt_a2, ok_a2 = app_a.sync_catalog_products(filial_id="102")
    cnt_b1, ok_b1 = app_b.sync_catalog_products(filial_id="101")
    assert (cnt_a1, ok_a1) == (2, True)
    assert (cnt_a2, ok_a2) == (2, True)
    assert (cnt_b1, ok_b1) == (2, True)

    with sqlite3.connect(db_file) as conn:
        rows = conn.execute(
            "SELECT tenant_id, filial_id, name FROM products "
            "WHERE code = '00042' ORDER BY tenant_id, filial_id"
        ).fetchall()
    assert rows == [
        ("tenant_a", "101", "Cola 1L (101)"),
        ("tenant_a", "102", "Cola 1L (102)"),
        ("tenant_b", "101", "Cola 1L (101)"),
    ]

    r1 = app_a.capture_prices(run_id="run-1", filial_id="101", products_sync_complete=ok_a1)
    assert r1.snapshot_complete is True
    assert r1.captured_price_count == 4
    assert all(e.change_kind == "added" for e in r1.events)

    # Duplicate run_id rejected
    with pytest.raises(ValueError, match="Duplicate run_id"):
        app_a.capture_prices(run_id="run-1", filial_id="101")

    # Price increase on (001, 00042, UZS)
    state["step"] = 2
    r2 = app_a.capture_prices(run_id="run-2", filial_id="101")
    assert r2.snapshot_complete is True
    assert len(r2.events) == 1
    ev = r2.events[0]
    assert ev.currency_code == "UZS"
    assert ev.old_price == Decimal("12500.50")
    assert ev.new_price == Decimal("13000.75")
    assert ev.change_kind == "increased"

    # Partial export missing 00099 MUST NOT emit 'removed'
    state["partial_prices"] = True
    r3 = app_a.capture_prices(run_id="run-3", filial_id="101", products_sync_complete=False)
    assert r3.snapshot_complete is False
    kinds = {e.change_kind for e in r3.events}
    assert "removed" not in kinds
    assert "not_observed_incomplete_snapshot" in kinds
    md = app_a.render_markdown_report(r3)
    assert "WARNING: INCOMPLETE/PARTIAL SNAPSHOT" in md

    # Duplicate price keys detected
    state["partial_prices"] = False
    state["dup_price"] = True
    r4 = app_a.capture_prices(run_id="run-4", filial_id="101")
    assert r4.snapshot_complete is False
    assert "001:00042:UZS" in r4.duplicate_price_keys
    state["dup_price"] = False

    # Partial price_types pagination detected
    state["partial_price_types"] = True
    r5 = app_a.capture_prices(run_id="run-5", filial_id="101", max_price_type_pages=1)
    assert r5.price_types_complete is False
    assert r5.snapshot_complete is False
    state["partial_price_types"] = False

    # Invalid Decimal rejected without committing partial run
    state["bad_decimal"] = True
    with pytest.raises(ValueError):
        app_a.capture_prices(run_id="run-bad-dec", filial_id="101")
    state["bad_decimal"] = False

    # Branch mismatch rejected
    state["branch_leak"] = True
    with pytest.raises(PermissionError, match="Organization isolation mismatch"):
        app_a.capture_prices(run_id="run-leak", filial_id="101")


def test_app_c_postgres_sync_f42_f43_isolation_resume_concurrency_and_exact_reconciliation(
    tmp_path: Path,
) -> None:
    assert "PRIMARY KEY (tenant_id, filial_id, stream_name)" in POSTGRES_DDL
    assert "PRIMARY KEY (tenant_id, stream_name, filial_id, deal_id)" in POSTGRES_DDL
    assert "NUMERIC(18, 4)" in POSTGRES_DDL
    assert (
        "ON CONFLICT (tenant_id, stream_name, filial_id, deal_id) DO UPDATE"
        in POSTGRES_UPSERT_ORDER_SQL
    )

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

    # 1. Mid-transaction rollback leaves zero committed rows/checkpoints
    db_rollback = tmp_path / "rollback.db"
    sim_fail = PostgresSyncSimulator(
        db_rollback, httpx.MockTransport(handler_ok), allowed_filial_ids={"101"}
    )
    with pytest.raises(RuntimeError, match="mid-transaction failure"):
        sim_fail.sync_orders_stream(filial_id="101", fail_after_stage=True)
    with sqlite3.connect(db_rollback) as conn:
        assert conn.execute("SELECT COUNT(*) FROM fact_orders").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM sync_checkpoints").fetchone()[0] == 0

    # 2. Multi-tenant & multi-branch checkpoint isolation + idempotency + simulation flags
    db_ok = tmp_path / "sync.db"
    sim_t1 = PostgresSyncSimulator(
        db_ok,
        httpx.MockTransport(handler_ok),
        allowed_filial_ids={"101"},
        tenant_id="tenant_one",
    )
    sim_t2 = PostgresSyncSimulator(
        db_ok,
        httpx.MockTransport(handler_ok),
        allowed_filial_ids={"101"},
        tenant_id="tenant_two",
    )
    s1 = sim_t1.sync_orders_stream(filial_id="101", run_id="t1-r1")
    s2 = sim_t2.sync_orders_stream(filial_id="101", run_id="t2-r1")
    assert s1.storage_backend == "sqlite_simulation"
    assert s1.postgres_live_verified is False
    assert s1.reconciliation.reconciled is True
    assert s2.reconciliation.reconciled is True
    assert s1.reconciliation.expected_total_amount == Decimal("1751.00")

    resumed = sim_t1.sync_orders_stream(filial_id="101", run_id="t1-r2")
    assert resumed.pages_fetched == 0
    assert resumed.rows_upserted == 2
    assert resumed.reconciliation.reconciled is True

    # 3. Cursor resume after partial interruption (max_pages=1 -> incremental resume completes)
    db_resume = tmp_path / "resume.db"
    sim_resume = PostgresSyncSimulator(
        db_resume, httpx.MockTransport(handler_ok), allowed_filial_ids={"101"}
    )
    part1 = sim_resume.sync_orders_stream(
        filial_id="101", max_pages=1, snapshot_mode="incremental", run_id="r-part1"
    )
    assert part1.extraction_completed is False
    assert part1.final_cursor == "5001"
    assert part1.reconciliation.reconciled is False
    assert "incomplete_extraction" in part1.reconciliation.reasons

    part2 = sim_resume.sync_orders_stream(
        filial_id="101", max_pages=5, snapshot_mode="incremental", run_id="r-part2"
    )
    assert part2.extraction_completed is True
    assert part2.final_cursor == "-1"
    assert part2.reconciliation.reconciled is True
    assert part2.reconciliation.actual_total_amount == Decimal("1751.00")

    # 4. Multi-filial stream preserves row_filial ownership rather than overwriting requested filial
    def handler_multi_filial(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [
                    {"filial_id": "101", "deal_id": "1", "status": "A", "total_amount": "100.00"},
                    {"filial_id": "102", "deal_id": "2", "status": "A", "total_amount": "200.00"},
                ],
                "meta": {"next_cursor": "-1"},
            },
        )

    sim_multi = PostgresSyncSimulator(
        tmp_path / "multi.db",
        httpx.MockTransport(handler_multi_filial),
        allowed_filial_ids={"101", "102"},
        strict_single_branch=False,
    )
    multi_sum = sim_multi.sync_orders_stream(filial_id="101")
    assert multi_sum.reconciliation.reconciled is True
    with sqlite3.connect(tmp_path / "multi.db") as conn:
        branches = {
            r[0]
            for r in conn.execute("SELECT filial_id FROM fact_orders ORDER BY deal_id").fetchall()
        }
    assert branches == {"101", "102"}

    # Strict single-branch mode rejects sibling branch row
    sim_strict = PostgresSyncSimulator(
        tmp_path / "strict.db",
        httpx.MockTransport(handler_multi_filial),
        allowed_filial_ids={"101", "102"},
        strict_single_branch=True,
    )
    with pytest.raises(PermissionError, match="sibling branch"):
        sim_strict.sync_orders_stream(filial_id="101")

    # 5. Unauthorized filial rejected; cursor cycle rejected
    with pytest.raises(PermissionError, match="not authorized"):
        sim_strict.sync_orders_stream(filial_id="999")

    def handler_cycle(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [], "meta": {"next_cursor": "0"}})

    sim_cycle = PostgresSyncSimulator(
        tmp_path / "cycle.db",
        httpx.MockTransport(handler_cycle),
        allowed_filial_ids={"101"},
    )
    with pytest.raises(RuntimeError, match="Cursor cycle"):
        sim_cycle.sync_orders_stream(filial_id="101")

    # 6. Duplicate records in source batch rejected by F43 exact reconciliation
    def handler_dup(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [
                    {"filial_id": "101", "deal_id": "7001", "status": "A", "total_amount": "50.00"},
                    {"filial_id": "101", "deal_id": "7001", "status": "A", "total_amount": "50.00"},
                ],
                "meta": {"next_cursor": "-1"},
            },
        )

    sim_dup = PostgresSyncSimulator(
        tmp_path / "dup.db", httpx.MockTransport(handler_dup), allowed_filial_ids={"101"}
    )
    dup_sum = sim_dup.sync_orders_stream(filial_id="101")
    assert dup_sum.reconciliation.reconciled is False
    assert "duplicate_source_records" in dup_sum.reconciliation.reasons

    # 7. F43 Negative reconciliation checks: excess row, missing row & wrong Decimal total rejected!
    with sqlite3.connect(db_ok) as conn:
        conn.execute(
            "INSERT INTO fact_orders"
            "(tenant_id, filial_id, deal_id, external_id, deal_time, status, total_amount) "
            "VALUES ('tenant_one', '101', '9999', 'EX', '14.12.2026', 'A', '500.00')"
        )
        conn.commit()
    neg_excess = sim_t1.reconcile(
        filial_id="101",
        stream_name="v2_order_list",
        source_records={("101", "5001"): Decimal("1500.25"), ("101", "5002"): Decimal("250.75")},
        existing_prior_records={},
        duplicate_source_ids=(),
        extraction_completed=True,
        mode="full",
        expected_cursor="-1",
    )
    assert neg_excess.reconciled is False
    assert "excess_target_records" in neg_excess.reasons
    assert "decimal_total_mismatch" in neg_excess.reasons

    neg_missing = sim_t1.reconcile(
        filial_id="101",
        stream_name="v2_order_list",
        source_records={
            ("101", "5001"): Decimal("1500.25"),
            ("101", "5002"): Decimal("250.75"),
            ("101", "9999"): Decimal("500.00"),
            ("101", "8888"): Decimal("10.00"),
        },
        existing_prior_records={},
        duplicate_source_ids=(),
        extraction_completed=True,
        mode="full",
        expected_cursor="-1",
    )
    assert neg_missing.reconciled is False
    assert "missing_target_records" in neg_missing.reasons

    # 8. Changed record delta updates existing row and reconciles exact Decimal
    amount_val = {"v": "100.00"}

    def handler_delta(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "filial_id": "101",
                        "deal_id": "8001",
                        "status": "B#W",
                        "total_amount": amount_val["v"],
                    }
                ],
                "meta": {"next_cursor": "-1"},
            },
        )

    db_delta = tmp_path / "delta.db"
    sim_delta = PostgresSyncSimulator(
        db_delta, httpx.MockTransport(handler_delta), allowed_filial_ids={"101"}
    )
    sim_delta.sync_orders_stream(filial_id="101", run_id="d1")
    with sqlite3.connect(db_delta) as conn:
        conn.execute(
            "UPDATE sync_checkpoints SET next_cursor = '0' "
            "WHERE tenant_id='default_tenant' AND filial_id='101'"
        )
        conn.commit()
    amount_val["v"] = "225.50"
    d2 = sim_delta.sync_orders_stream(filial_id="101", run_id="d2")
    assert d2.reconciliation.reconciled is True
    assert d2.reconciliation.actual_total_amount == Decimal("225.50")

    # 9. Concurrent synchronization attempts serialize safely under BEGIN IMMEDIATE + busy_timeout
    db_conc = tmp_path / "conc.db"
    errors: list[Exception] = []

    def worker(filial: str) -> None:
        try:
            def _h(_r: httpx.Request) -> httpx.Response:
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "filial_id": filial,
                                "deal_id": f"D-{filial}",
                                "status": "A",
                                "total_amount": "10.00",
                            }
                        ],
                        "meta": {"next_cursor": "-1"},
                    },
                )

            worker_sim = PostgresSyncSimulator(
                db_conc, httpx.MockTransport(_h), allowed_filial_ids={filial}
            )
            res = worker_sim.sync_orders_stream(filial_id=filial, run_id=f"conc-{filial}")
            assert res.reconciliation.reconciled is True
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(str(100 + i),)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors


def test_all_three_reference_apps_runnable_via_cli_entrypoints() -> None:
    for mod, extra in (
        ("smartup.apps.api_explorer", ["--query", "narx"]),
        ("smartup.apps.price_monitor", []),
        ("smartup.apps.postgres_sync", []),
    ):
        proc = subprocess.run(  # noqa: S603
            [sys.executable, "-m", mod, *extra],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"{mod} failed: {proc.stdout}\n{proc.stderr}"
        if mod == "smartup.apps.postgres_sync":
            data = json.loads(proc.stdout)
            assert data["reconciled"] is True
            assert data["storage_backend"] == "sqlite_simulation"


def test_f49_empty_partial_missing_currency_and_complete_baseline_price_monitor(
    tmp_path: Path,
) -> None:
    mode: dict[str, object] = {"case": "complete_v1"}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("inventory$list"):
            if request.headers["cursor"] == "0" and mode["case"] == "partial_prod":
                return httpx.Response(
                    200,
                    json={
                        "data": [{"product_id": "10", "code": "00042", "name": "Cola"}],
                        "meta": {"next_cursor": "10"},
                    },
                )
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"product_id": "10", "code": "00042", "name": "Cola"},
                        {"product_id": "11", "code": "00099", "name": "Water"},
                    ],
                    "meta": {"next_cursor": "-1"},
                },
            )
        if request.url.path.endswith("price_type$export"):
            return httpx.Response(
                200,
                json={
                    "count": "2",
                    "data": [
                        {"price_type_id": "1", "code": "001", "name": "Retail"},
                        {"price_type_id": "2", "code": "002", "name": "Wholesale"},
                    ],
                },
            )
        if request.url.path.endswith("product_price$export"):
            c = mode["case"]
            if c == "empty_prices":
                return httpx.Response(
                    200,
                    json={
                        "inventory": [],
                        "limits": {"has_limit": "N", "limit_quant": "", "left_limit_quant": ""},
                    },
                )
            if c == "unknown_quota":
                return httpx.Response(
                    200,
                    json={
                        "inventory": [
                            {
                                "product_code": "00042",
                                "prices": [
                                    {"price_type_code": "001", "currency_code": "UZS", "price": "1"},  # noqa: E501
                                    {"price_type_code": "002", "currency_code": "UZS", "price": "1"},  # noqa: E501
                                ],
                            }
                        ]
                    },
                )
            if c == "missing_currency":
                return httpx.Response(
                    200,
                    json={
                        "inventory": [
                            {
                                "product_code": "00042",
                                "prices": [
                                    {"price_type_code": "001", "price": "500.00"},
                                    {"price_type_code": "002", "currency_code": "UZS", "price": "6"},  # noqa: E501
                                ],
                            }
                        ],
                        "limits": {"has_limit": "N", "limit_quant": "", "left_limit_quant": ""},
                    },
                )
            p1 = "100.00" if c == "complete_v1" else "150.00"
            items = [
                {
                    "product_code": "00042",
                    "prices": [
                        {"price_type_code": "001", "currency_code": "UZS", "price": p1},
                        {"price_type_code": "002", "currency_code": "USD", "price": "1.00"},
                    ],
                }
            ]
            if c == "complete_v1":
                items.append(
                    {
                        "product_code": "00099",
                        "prices": [
                            {"price_type_code": "001", "currency_code": "UZS", "price": "40.00"},
                            {"price_type_code": "002", "currency_code": "USD", "price": "0.50"},
                        ],
                    }
                )
            return httpx.Response(
                200,
                json={
                    "inventory": items,
                    "limits": {"has_limit": "N", "limit_quant": "", "left_limit_quant": ""},
                },
            )
        return httpx.Response(404)

    app = PriceMonitorApp(tmp_path / "f49.db", httpx.MockTransport(handler))

    # 1. Without product sync, capture MUST NOT default products_sync_complete=True
    r_unsynced = app.capture_prices(
        run_id="r-unsynced", filial_id="101", products_sync_complete=True
    )
    assert r_unsynced.products_sync_complete is False
    assert r_unsynced.snapshot_complete is False
    assert all(
        e.change_kind not in ("added", "removed", "increased", "decreased")
        for e in r_unsynced.events
    )

    # Partial product sync also blocks completeness
    mode["case"] = "partial_prod"
    _, ok_part = app.sync_catalog_products(filial_id="101", max_pages=1)
    assert ok_part is False
    r_part_prod = app.capture_prices(run_id="r-part-prod", filial_id="101")
    assert r_part_prod.products_sync_complete is False
    assert r_part_prod.snapshot_complete is False

    # 2. Complete baseline run r-c1
    mode["case"] = "complete_v1"
    _, ok_full = app.sync_catalog_products(filial_id="101")
    assert ok_full is True
    r_c1 = app.capture_prices(run_id="r-c1", filial_id="101")
    assert r_c1.snapshot_complete is True
    assert r_c1.captured_price_count == 4

    # 3. Empty export MUST detect all missing price types & reject false removals
    mode["case"] = "empty_prices"
    r_empty = app.capture_prices(run_id="r-empty", filial_id="101")
    assert r_empty.snapshot_complete is False
    assert r_empty.missing_price_types == ("001", "002")
    assert all(e.change_kind == "not_observed_incomplete_snapshot" for e in r_empty.events)

    # 4. Unknown quota & missing currency MUST prevent completeness and NOT assume UZS
    mode["case"] = "unknown_quota"
    r_uq = app.capture_prices(run_id="r-uq", filial_id="101")
    assert r_uq.snapshot_complete is False
    assert r_uq.product_prices_complete is False

    mode["case"] = "missing_currency"
    r_mc = app.capture_prices(run_id="r-mc", filial_id="101")
    assert r_mc.snapshot_complete is False
    assert any("UZS not assumed" in w for w in r_mc.warnings)
    with sqlite3.connect(tmp_path / "f49.db") as conn:
        cur_vals = {
            r[0]
            for r in conn.execute(
                "SELECT currency_code FROM price_snapshots WHERE run_id='r-mc'"
            ).fetchall()
        }
    assert "UNKNOWN_CURRENCY" in cur_vals

    # 5. Next complete run r-c2 compares against r-c1 (most recent COMPLETE snapshot),
    # skipping incomplete runs r-empty, r-uq, and r-mc in between!
    mode["case"] = "complete_v2"
    r_c2 = app.capture_prices(run_id="r-c2", filial_id="101")
    assert r_c2.snapshot_complete is True
    by_pair = {(e.product_code, e.price_type_code, e.currency_code): e for e in r_c2.events}
    assert by_pair[("00042", "001", "UZS")].change_kind == "increased"
    assert by_pair[("00042", "001", "UZS")].old_price == Decimal("100.00")
    assert by_pair[("00042", "001", "UZS")].new_price == Decimal("150.00")
    assert by_pair[("00099", "001", "UZS")].change_kind == "removed"


def test_f50_completed_checkpoint_corruption_scope_change_and_new_generation(
    tmp_path: Path,
) -> None:
    batch = {"ver": 1}

    def handler(_req: httpx.Request) -> httpx.Response:
        if batch["ver"] == 1:
            rows = [{"filial_id": "101", "deal_id": "D1", "status": "A", "total_amount": "100.00"}]
        elif batch["ver"] == 2:
            rows = [
                {"filial_id": "101", "deal_id": "D2", "status": "B#N", "total_amount": "250.00"}
            ]
        else:
            rows = [{"filial_id": "101", "deal_id": "D3", "status": "A", "total_amount": "50.00"}]
        return httpx.Response(200, json={"data": rows, "meta": {"next_cursor": "-1"}})

    db_path = tmp_path / "f50.db"
    sim = PostgresSyncSimulator(
        db_path, httpx.MockTransport(handler), allowed_filial_ids={"101"}, tenant_id="t_f50"
    )

    # 1. Newly verified gen=1
    s1 = sim.sync_orders_stream(filial_id="101", run_id="r1")
    assert s1.sync_generation == 1
    assert s1.run_outcome == "newly_verified"
    assert s1.reconciliation.verification_status == "newly_verified"

    # 2. Clean no-op resume matches source_manifest
    s_noop = sim.sync_orders_stream(filial_id="101", run_id="r1-noop")
    assert s_noop.pages_fetched == 0
    assert s_noop.run_outcome == "no_op_resume"
    assert s_noop.reconciliation.verification_status == "previously_completed_verified"
    assert s_noop.reconciliation.reconciled is True

    # 3. Target corruption AFTER completion MUST fail independent reconciliation!
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE fact_orders SET total_amount = '999.99' WHERE deal_id = 'D1'")
        conn.commit()
    s_corrupt = sim.sync_orders_stream(filial_id="101", run_id="r1-corrupt")
    assert s_corrupt.reconciliation.reconciled is False
    assert s_corrupt.run_outcome == "stale_or_corrupted_target"
    assert s_corrupt.reconciliation.verification_status == "stale_or_corrupted_target"
    assert "decimal_value_mismatch" in s_corrupt.reconciliation.reasons

    # 4. Changed authorized branch set MUST fail scope verification!
    sim_changed_scope = PostgresSyncSimulator(
        db_path,
        httpx.MockTransport(handler),
        allowed_filial_ids={"101", "102"},
        tenant_id="t_f50",
    )
    s_scope = sim_changed_scope.sync_orders_stream(filial_id="101", run_id="r-scope")
    assert s_scope.reconciliation.reconciled is False
    assert s_scope.run_outcome == "scope_changed"
    assert s_scope.reconciliation.scope_consistent is False
    assert "authorized_scope_mismatch" in s_scope.reconciliation.reasons

    # 5. Completed cursor '-1' MUST NOT block starting a new full sync generation
    batch["ver"] = 2
    s_gen2 = sim.sync_orders_stream(
        filial_id="101", run_id="r2", snapshot_mode="full", start_new_generation=True
    )
    assert s_gen2.sync_generation == 2
    assert s_gen2.run_outcome == "newly_verified"
    assert s_gen2.reconciliation.reconciled is True
    assert s_gen2.reconciliation.actual_total_amount == Decimal("250.00")

    # 6. Subsequent incremental generation appends cleanly while preserving prior baseline
    batch["ver"] = 3
    s_gen3 = sim.sync_orders_stream(
        filial_id="101", run_id="r3", snapshot_mode="incremental", start_new_generation=True
    )
    assert s_gen3.sync_generation == 3
    assert s_gen3.reconciliation.reconciled is True
    assert s_gen3.reconciliation.actual_total_amount == Decimal("300.00")

