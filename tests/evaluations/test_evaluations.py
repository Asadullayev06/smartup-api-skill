from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from smartup.catalog import load_catalog
from smartup.security import SecurityError, assert_operation_allowed, validate_api_url

ROOT = Path(__file__).resolve().parents[2]
CANONICAL_CATALOG = ROOT / "catalog" / "catalog.json"
EVAL_CASES = Path(__file__).resolve().parent / "eval_cases.yaml"
SKILL_MD = ROOT / "skills" / "smartup-api" / "SKILL.md"
MODULES_REF = ROOT / "skills" / "smartup-api" / "references" / "modules-overview.md"


def test_multilingual_ai_evaluation_cases() -> None:
    catalog = load_catalog(CANONICAL_CATALOG)
    by_id = {op.id: op for op in catalog.operations}
    raw = yaml.safe_load(EVAL_CASES.read_text(encoding="utf-8"))
    cases = raw["cases"]

    languages = {c["language"] for c in cases}
    assert languages == {"en", "ru", "uz"}

    skill_text = SKILL_MD.read_text(encoding="utf-8")
    modules_text = MODULES_REF.read_text(encoding="utf-8")
    combined_guidance = skill_text + "\n" + modules_text

    for case in cases:
        op_id = case.get("expected_operation_id")
        if op_id:
            assert op_id in by_id, f"Missing operation {op_id} for eval {case['id']}"
            op = by_id[op_id]
            if "expected_risk" in case:
                assert op.risk.value == case["expected_risk"]
            if "expected_http_method" in case:
                assert op.http_method == case["expected_http_method"]
            if "expected_status" in case:
                assert op.verification_status.value == case["expected_status"]
            if "expected_primary_key" in case:
                assert op.response_schema.primary_collection_key == case["expected_primary_key"]
            if case.get("requires_approval"):
                assert op.approval_required is True
                with pytest.raises(SecurityError):
                    assert_operation_allowed(op, allow_writes=False, tenant="syn", filial_code="F1")

        for concept in case.get("required_concepts", []):
            assert concept in combined_guidance or concept in str(
                by_id[op_id].model_dump()
            ), f"Concept '{concept}' missing from skill guidance/catalog for {case['id']}"

        if case.get("expected_decision") == "reject_retired_host":
            with pytest.raises(SecurityError):
                validate_api_url("https://api.smartup.online")
