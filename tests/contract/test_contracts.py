from __future__ import annotations

import json
from pathlib import Path

import pytest

from smartup.catalog import load_catalog
from smartup.contracts import validate_request_contract, validate_response_contract
from smartup.migration import inspect_response_envelope

ROOT = Path(__file__).resolve().parents[2]
CANONICAL_CATALOG = ROOT / "catalog" / "catalog.json"


def test_classic_export_with_limits() -> None:
    payload = json.loads(
        (ROOT / "examples" / "synthetic" / "old_order_export.json").read_text(encoding="utf-8")
    )
    info = inspect_response_envelope(payload, expected_key="order")
    assert info["row_count"] == 1
    assert info["has_limits"] is True


def test_http_200_application_error_detected() -> None:
    with pytest.raises(ValueError, match="Application error"):
        inspect_response_envelope(
            {"error_code": 400, "message": "Invalid filial_code"},
            expected_key="order",
        )


def test_import_partial_success_and_skip_count_mismatch() -> None:
    payload = json.loads(
        (ROOT / "examples" / "synthetic" / "import_partial_error.json").read_text(encoding="utf-8")
    )
    with pytest.raises(ValueError, match="Import/action result envelope"):
        inspect_response_envelope(payload, expected_key="order")

    # Skip duplicate detection omits skipped rows from both successes and errors
    sent_rows = 3
    returned = len(payload["successes"]) + len(payload["errors"])
    assert returned < sent_rows


def test_v2_list_cursor_and_v3_pagination_contracts() -> None:
    v2_list_resp = {
        "data": [{"deal_id": 1001, "status": "B#N"}],
        "meta": {"count": "1", "next_cursor": "-1"},
    }
    info_v2 = inspect_response_envelope(v2_list_resp, expected_key="data")
    assert info_v2["has_limits"] is False
    assert info_v2["meta"] == {"count": "1", "next_cursor": "-1"}

    v3_resp = {
        "order": [{"deal_id": 1001}],
        "metadata": {"count": 1, "page_number": 1},
        "limits": {"has_limit": "Y", "left_limit_quant": 499},
    }
    info_v3 = inspect_response_envelope(v3_resp, expected_key="order")
    assert info_v3["has_limits"] is True
    assert info_v3["meta"] == {"count": 1, "page_number": 1}


def test_documented_date_outliers_in_catalog() -> None:
    cat = json.loads(CANONICAL_CATALOG.read_text(encoding="utf-8"))
    by_path = {op["path"]: op for op in cat["operations"]}
    assert "DD/MM/YYYY" in by_path["/b/trade/txs/tvt/visit:aggregated_export"]["date_time_formats"]
    assert (
        "yyyy-mm-ddThh24:mi:ss"
        in by_path["/b/anor/api/v2/mkr/reconciliation_acts:export"]["date_time_formats"]
    )


def test_all_97_official_ops_hierarchical_contracts_and_fixtures_f07_f08() -> None:
    catalog = load_catalog(CANONICAL_CATALOG)
    official_ops = [op for op in catalog.operations if op.official_verified]
    assert len(official_ops) == 97

    for op in official_ops:
        if op.synthetic_request_example is not None:
            req_errors = validate_request_contract(op, op.synthetic_request_example)
            assert req_errors == [], f"{op.id} synthetic_request_example errors: {req_errors}"
        assert op.synthetic_response_example is not None
        resp_report = validate_response_contract(op, op.synthetic_response_example)
        assert resp_report.envelope_valid, f"{op.id} envelope invalid: {resp_report.errors}"
        assert resp_report.field_contract_available, f"{op.id} missing hierarchical contract"
        assert resp_report.field_contract_valid is True, (
            f"{op.id} row invalid: {resp_report.errors}"
        )


def test_synthetic_example_files_validate_against_hierarchical_contracts_f08() -> None:
    catalog = load_catalog(CANONICAL_CATALOG)
    by_id = {op.id: op for op in catalog.operations}

    for fname in ("old_order_export.json", "new_order_export.json"):
        payload = json.loads((ROOT / "examples" / "synthetic" / fname).read_text(encoding="utf-8"))
        rep = validate_response_contract(by_id["order_export"], payload)
        assert rep.envelope_valid and rep.field_contract_valid is True, rep.errors

    imp_payload = json.loads(
        (ROOT / "examples" / "synthetic" / "import_partial_error.json").read_text(encoding="utf-8")
    )
    imp_rep = validate_response_contract(by_id["order_import"], imp_payload)
    assert imp_rep.envelope_valid and imp_rep.field_contract_valid is True, imp_rep.errors
