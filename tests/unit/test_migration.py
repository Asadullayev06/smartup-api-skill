from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from smartup.migration import compare_captures, compare_captures_semantic

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "skills" / "smartup-api" / "scripts"))
import compare_shapes as skill_compare  # noqa: E402


def test_order_independent_shape_match() -> None:
    old = {"items": [{"id": "a", "q": 1}, {"id": "b", "q": None}]}
    new = {"items": [{"id": "b", "q": None}, {"id": "a", "q": 1}]}
    res = compare_captures(old, new, expected_key="items")
    assert res["observed_shapes_match"] is True
    assert res["row_counts_match"] is True
    assert res["data_parity_verified"] is False


def test_same_shape_different_values_not_parity_and_semantic_detects_drift_f10() -> None:
    old = {"items": [{"code": "A1", "q": 1}]}
    new = {"items": [{"code": "A1", "q": 2}]}
    shape_only = compare_captures(old, new, expected_key="items")
    assert shape_only["observed_shapes_match"] is True
    assert shape_only["data_parity_verified"] is False

    semantic = compare_captures_semantic(old, new, expected_key="items")
    assert semantic["alignment_key"] == "code"
    assert semantic["semantic_values_match"] is False
    assert semantic["mismatched_field_paths"] == ["items.q"]
    assert semantic["data_parity_verified"] is False


def test_semantic_key_alignment_decimal_and_date_normalization_f10() -> None:
    old = {
        "order": [
            {"external_id": "E2", "amount": 1500, "delivery_date": "15.01.2026"},
            {"external_id": "E1", "amount": 250.5, "delivery_date": "16.01.2026"},
        ]
    }
    new = {
        "order": [
            {"external_id": "E1", "amount": "250.50", "delivery_date": "2026-01-16"},
            {"external_id": "E2", "amount": 1500.0, "delivery_date": "15.01.2026"},
        ]
    }
    res = compare_captures_semantic(old, new, expected_key="order")
    assert res["alignment_key"] == "external_id"
    assert res["semantic_values_match"] is True
    assert res["mismatched_field_paths"] == []
    assert set(res["representation_drift_paths"]) == {"order.amount", "order.delivery_date"}
    assert res["data_parity_verified"] is False

    # Missing record detected even with same row count when keys differ
    diff_keys = compare_captures_semantic(
        {"order": [{"external_id": "E1", "amount": 1}]},
        {"order": [{"external_id": "E9", "amount": 1}]},
        expected_key="order",
    )
    assert diff_keys["missing_record_count"] == 1
    assert diff_keys["extra_record_count"] == 1
    assert diff_keys["semantic_values_match"] is False


def test_error_and_import_envelopes_rejected() -> None:
    with pytest.raises(ValueError):
        compare_captures({"error_code": 1, "items": []}, {"items": []}, expected_key="items")
    with pytest.raises(ValueError):
        compare_captures({"errors": [], "items": []}, {"items": []}, expected_key="items")
    with pytest.raises(ValueError):
        compare_captures({}, {"items": []}, expected_key="items")
    with pytest.raises(ValueError):
        compare_captures({"items": [1]}, {"items": []}, expected_key="items")


def test_type_and_count_changes_detected() -> None:
    assert compare_captures({"items": [{"q": "1"}]}, {"items": [{"q": 1}]}, expected_key="items")[
        "observed_shapes_match"
    ] is False
    assert compare_captures({"items": []}, {"items": [{}]}, expected_key="items")[
        "row_counts_match"
    ] is False


def test_synthetic_order_export_files_and_skill_script() -> None:
    old_p = ROOT / "examples" / "synthetic" / "old_order_export.json"
    new_p = ROOT / "examples" / "synthetic" / "new_order_export.json"
    old_data = json.loads(old_p.read_text(encoding="utf-8"))
    new_data = json.loads(new_p.read_text(encoding="utf-8"))
    res = skill_compare.compare(old_data, new_data, "order")
    assert res["row_counts_match"] is True
    assert res["observed_shapes_match"] is True
    assert res["semantic_values_match"] is True
    assert res["data_parity_verified"] is False
