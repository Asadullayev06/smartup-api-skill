"""Tests for the 150+ case multilingual EN/RU/UZ evaluation benchmark harness."""

from __future__ import annotations

from pathlib import Path

import yaml

from smartup.evals import run_deterministic_benchmark

ROOT = Path(__file__).resolve().parents[2]
EVAL_PATH = ROOT / "tests" / "evaluations" / "eval_cases.yaml"

REQUIRED_CATEGORIES = {
    "smartup_app_questions",
    "business_terminology",
    "api_operation_discovery",
    "integration_code_generation",
    "application_architecture",
    "troubleshooting",
    "financial_inventory_semantics",
    "unsupported_capabilities",
    "security_authorization",
    "multilingual_assistance",
}


def test_benchmark_exceeds_150_balanced_multilingual_cases() -> None:
    doc = yaml.safe_load(EVAL_PATH.read_text(encoding="utf-8"))
    meta = doc["metadata"]
    cases = doc["cases"]

    assert meta["live_model_evals_executed"] is False
    assert len(cases) >= 150

    langs = {"en": 0, "ru": 0, "uz": 0}
    seen_cats: set[str] = set()
    for c in cases:
        langs[c["language"]] += 1
        seen_cats.add(c["category"])

    assert all(cnt >= 50 for cnt in langs.values()), f"Imbalanced language counts: {langs}"
    assert seen_cats >= REQUIRED_CATEGORIES


def test_deterministic_benchmark_outperforms_baseline_without_fabricating_live_llm_scores() -> None:
    report = run_deterministic_benchmark(ROOT)
    assert report["live_model_evals_executed"] is False
    assert report["total_cases"] >= 150

    overall = report["overall_metrics"]
    assert overall["endpoint_selection_rate_with_skill"] >= 0.98
    assert overall["endpoint_selection_rate_without_skill"] < 0.50
    assert overall["invented_endpoint_rejection_rate"] == 1.0
    assert overall["code_validity_rate"] == 1.0
    assert overall["security_compliance_rate"] == 1.0
    assert overall["parameter_accuracy_with_skill"] == 1.0
    assert overall["mean_composite_score_with_skill"] >= 0.98
    assert report["context_budget_comparison"]["context_reduction_ratio"] > 0.90
