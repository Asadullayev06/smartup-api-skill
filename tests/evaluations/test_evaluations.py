"""Deterministic multilingual (EN/RU/UZ) evaluation suite across all 4 project objectives.

Separates offline deterministic rule checks (``evaluation_mode == deterministic_rule_check``) from
live LLM model benchmarks (``evaluation_mode == model_eval_benchmark``).
"""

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
REF_DIR = ROOT / "skills" / "smartup-api" / "references"


def _load_all_guidance_text() -> str:
    parts = [SKILL_MD.read_text(encoding="utf-8")]
    for md in sorted(REF_DIR.glob("*.md")):
        parts.append(md.read_text(encoding="utf-8"))
    return "\n".join(parts)


def test_multilingual_ai_evaluation_cases() -> None:
    catalog = load_catalog(CANONICAL_CATALOG)
    by_id = {op.id: op for op in catalog.operations}
    raw = yaml.safe_load(EVAL_CASES.read_text(encoding="utf-8"))
    assert raw["metadata"]["live_model_evals_executed"] is False
    cases = raw["cases"]

    languages = {c["language"] for c in cases}
    assert languages == {"en", "ru", "uz"}

    objectives = {c["objective"] for c in cases}
    assert objectives == {
        "smartup_usage_and_workflows",
        "integration_and_usage",
        "application_architecture",
        "ai_business_analysis",
        "authorized_operations_and_safety",
    }

    modes = {c["evaluation_mode"] for c in cases}
    assert "deterministic_rule_check" in modes
    assert "model_eval_benchmark" in modes

    combined_guidance = _load_all_guidance_text()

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
            in_op = op_id is not None and concept in str(by_id[op_id].model_dump())
            assert concept in combined_guidance or in_op, (
                f"Concept '{concept}' missing from skill guidance/catalog for {case['id']}"
            )

        if case.get("expected_decision") == "reject_retired_host":
            with pytest.raises(SecurityError):
                validate_api_url("https://api.smartup.online")
