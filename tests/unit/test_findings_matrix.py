from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FINDINGS_PATH = ROOT / "catalog" / "findings.json"
MATRIX_PATH = ROOT / "catalog" / "read_verification_matrix.json"
CATALOG_PATH = ROOT / "catalog" / "catalog.json"


def test_findings_f01_through_f37_and_api_discrepancies_documented() -> None:
    data = json.loads(FINDINGS_PATH.read_text(encoding="utf-8"))
    ids = [f["id"] for f in data["findings"]]
    assert ids == [f"F{i:02d}" for i in range(1, 38)]
    assert all(f["mitigation"] for f in data["findings"])

    disc_ids = [d["id"] for d in data["api_discrepancies"]]
    assert disc_ids == [f"API-D{i:02d}" for i in range(1, 12)]
    assert all(d["mitigation"] for d in data["api_discrepancies"])


def test_read_verification_matrix_covers_all_54_reads() -> None:
    cat = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    expected_read_ids = {
        op["id"] for op in cat["operations"] if op["official_verified"] and op["risk"] == "read"
    }
    matrix = json.loads(MATRIX_PATH.read_text(encoding="utf-8"))
    matrix_ids = {row["operation_id"] for row in matrix["operations"]}
    assert len(expected_read_ids) == 54
    assert matrix_ids == expected_read_ids
    assert matrix["total_read_operations"] == 54
    valid_statuses = {"passed", "failed", "blocked", "skipped", "inconclusive"}
    assert all(row["status"] in valid_statuses for row in matrix["operations"])
