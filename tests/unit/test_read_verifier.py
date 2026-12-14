from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from smartup.auth import load_runtime_config
from smartup.catalog import load_catalog
from smartup.read_verifier import (
    VerificationOutcome,
    build_bounded_read_payload,
    resolve_project_code,
    run_read_verification,
)
from smartup.security import SecurityError

ROOT = Path(__file__).resolve().parents[2]
CANONICAL_CATALOG = ROOT / "catalog" / "catalog.json"


def _make_config():
    return load_runtime_config(
        {
            "SMARTUP_API_AUTH": "__PROXY_PLACEHOLDER__",
            "SMARTUP_BASE_URL": "https://app-api.smartup.online",
            "SMARTUP_FILIAL_ID": "SYN-FILIAL",
            "SMARTUP_ENVIRONMENT": "sandbox",
            "SMARTUP_LIVE_TESTS": "1",
            "SMARTUP_ALLOW_WRITES": "false",
            "SMARTUP_TIMEZONE": "Asia/Tashkent",
            "SMARTUP_AUTH_MODE": "proxy",
        }
    )


def test_verifier_refuses_writes_destructive_and_unsupported() -> None:
    catalog = load_catalog(CANONICAL_CATALOG)
    cfg = _make_config()
    for bad_id in ("order_import", "order_change_status", "staff_export"):
        with pytest.raises(SecurityError):
            run_read_verification(catalog, cfg, operation_ids=[bad_id])


def test_project_code_resolution_strategies_f01() -> None:
    catalog = load_catalog(CANONICAL_CATALOG)
    by_id = {op.id: op for op in catalog.operations}
    price_type = by_id["price_type"]
    assert resolve_project_code(price_type, strategy="path") == "anor"
    assert resolve_project_code(price_type, strategy="doc_example") == "trade"


def test_bounded_payload_date_outliers_f05_f08() -> None:
    catalog = load_catalog(CANONICAL_CATALOG)
    by_id = {op.id: op for op in catalog.operations}
    ref_now = datetime(2026, 12, 14, 12, 0, tzinfo=ZoneInfo("Asia/Tashkent"))

    body_agg, _ = build_bounded_read_payload(
        by_id["visit_aggregated_export"], reference_now=ref_now
    )
    assert body_agg == {"from": "13/12/2026", "to": "13/12/2026"}

    body_rec, _ = build_bounded_read_payload(
        by_id["v2_reconciliation_act_export"], reference_now=ref_now
    )
    assert body_rec["begin_date"] == "2026-12-13T00:00:00"
    assert body_rec["end_date"] == "2026-12-13T23:59:59"

    body_list, hdr_list = build_bounded_read_payload(by_id["v2_order_list"], reference_now=ref_now)
    assert body_list == {}
    assert hdr_list == {"limit": "1"}


def test_mock_transport_outcomes_and_quota_protection() -> None:
    catalog = load_catalog(CANONICAL_CATALOG)
    cfg = _make_config()

    def handler(request: httpx.Request) -> httpx.Response:
        # Ensure proxy auth placeholder was sent untouched and never leaked
        assert request.headers["Authorization"] == "Basic __PROXY_PLACEHOLDER__"
        assert request.headers["filial_id"] == "SYN-FILIAL"
        if request.url.path.endswith("price_type$export"):
            return httpx.Response(
                200,
                json={"count": 1, "data": [{"code": "SYN-PT"}]},
            )
        if request.url.path.endswith("room$export"):
            return httpx.Response(
                200,
                json={
                    "room": [],
                    "limits": {"has_limit": "Y", "left_limit_quant": 15},
                },
            )
        if request.url.path.endswith("order$export"):
            return httpx.Response(
                200,
                json={"error_code": 400, "message": "Authorization: Basic leak_check"},
            )
        return httpx.Response(403, text="External access denied")

    results = run_read_verification(
        catalog,
        cfg,
        operation_ids=["price_type", "room", "order_export"],
        max_requests=5,
        min_remaining_quota=20,
        transport=httpx.MockTransport(handler),
    )

    assert [r.outcome for r in results] == [
        VerificationOutcome.PASSED,
        VerificationOutcome.INCONCLUSIVE,
        VerificationOutcome.SKIPPED,
    ]
    # room returned left_limit_quant=15 <= 20, so order_export was skipped safely
    assert results[0].has_limits_object is False
    assert results[1].row_count == 0
    assert results[1].left_limit_quant == 15


def test_http_200_error_and_redirect_and_sanitization() -> None:
    catalog = load_catalog(CANONICAL_CATALOG)
    cfg = _make_config()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("order$export"):
            return httpx.Response(
                200,
                json={"error_code": 500, "message": "Bad Authorization: Basic secret_xyz"},
            )
        if request.url.path.endswith("balance$export"):
            return httpx.Response(
                302,
                headers={"Location": "https://evil.example.com/steal"},
            )
        return httpx.Response(200, text="Доступ запрещен к внешнему API")

    results = run_read_verification(
        catalog,
        cfg,
        operation_ids=["order_export", "balance", "producer"],
        max_requests=5,
        transport=httpx.MockTransport(handler),
    )

    assert results[0].outcome == VerificationOutcome.FAILED
    assert "secret_xyz" not in json.dumps(results[0].to_dict())
    assert results[1].outcome == VerificationOutcome.FAILED
    assert "Redirect" in results[1].notes
    assert results[2].outcome == VerificationOutcome.BLOCKED
