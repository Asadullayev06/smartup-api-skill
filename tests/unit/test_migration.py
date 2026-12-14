from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from smartup.migration import compare_captures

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


def test_same_shape_different_values_not_parity() -> None:
    res = compare_captures({"items": [{"q": 1}]}, {"items": [{"q": 2}]}, expected_key="items")
    assert res["observed_shapes_match"] is True
    assert res["data_parity_verified"] is False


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
    assert res["data_parity_verified"] is False
