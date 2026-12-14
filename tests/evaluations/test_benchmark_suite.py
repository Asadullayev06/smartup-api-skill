"""Tests for the 150+ case multilingual EN/RU/UZ evaluation benchmark harness."""

from __future__ import annotations

from pathlib import Path

import yaml

from smartup.evals import run_deterministic_benchmark

ROOT = Path(__file__).resolve().parents[2]
EVAL_PATH = ROOT / "tests" / "evaluations" / "eval_cases.yaml"
HELD_OUT_PATH = ROOT / "tests" / "evaluations" / "held_out_cases.yaml"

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


def test_benchmark_exceeds_150_balanced_multilingual_plus_held_out_cases() -> None:
    doc = yaml.safe_load(EVAL_PATH.read_text(encoding="utf-8"))
    ho_doc = yaml.safe_load(HELD_OUT_PATH.read_text(encoding="utf-8"))
    meta = doc["metadata"]
    cases = doc["cases"]
    ho_cases = ho_doc["cases"]

    assert meta["live_model_evals_executed"] is False
    assert len(cases) == 168
    assert len(ho_cases) == 24

    langs = {"en": 0, "ru": 0, "uz": 0}
    seen_cats: set[str] = set()
    for c in cases:
        langs[c["language"]] += 1
        seen_cats.add(c["category"])

    assert all(cnt == 56 for cnt in langs.values()), f"Imbalanced language counts: {langs}"
    assert seen_cats >= REQUIRED_CATEGORIES

    ho_langs = {"en": 0, "ru": 0, "uz": 0}
    for c in ho_cases:
        ho_langs[c["language"]] += 1
    assert all(cnt == 8 for cnt in ho_langs.values()), f"Imbalanced held-out counts: {ho_langs}"


def test_f39_separated_benchmark_strict_denominators_and_baselines() -> None:
    report = run_deterministic_benchmark(ROOT)
    assert report["evaluation_methodology"] == "F39_comparable_retrieval_and_strict_denominators"
    assert report["live_model_evals_executed"] is False
    assert report["actual_model_evaluations"]["status"] == "not_evaluated"
    assert report["actual_model_evaluations"]["live_model_evals_executed"] is False

    # 1. Catalog consistency checks
    cons = report["catalog_consistency_checks"]
    assert cons["primary_dataset"] == {
        "total": 168,
        "valid_expected_ids": 146,
        "invalid_expected_ids": 0,
    }
    assert cons["held_out_dataset"] == {
        "total": 24,
        "valid_expected_ids": 23,
        "invalid_expected_ids": 0,
    }

    # 2. Deterministic retrieval tests (strict denominators: conceptual cases excluded!)
    combined = report["deterministic_retrieval_and_safety"]["combined"]
    assert combined["total_cases"] == 192
    rc = combined["retrieval_comparison"]
    exact = rc["exact_id_baseline"]
    lex = rc["basic_lexical_baseline"]
    skill = rc["skill_discovery"]

    assert exact["applicable_cases"] == 164
    assert lex["applicable_cases"] == 164
    assert skill["applicable_cases"] == 164

    assert skill["top1_accuracy"] > lex["top1_accuracy"] > exact["top1_accuracy"]
    assert skill["top3_recall"] > lex["top3_recall"] > exact["top3_recall"]
    assert skill["top5_recall"] > lex["top5_recall"] > exact["top5_recall"]
    assert skill["mrr"] > lex["mrr"] > exact["mrr"]
    assert skill["top1_accuracy"] >= 0.55
    assert skill["top5_recall"] >= 0.80

    # Held-out dataset must remain non-zero and beat both baselines without overfitting
    held_out = report["deterministic_retrieval_and_safety"]["held_out_dataset"]
    assert held_out["total_cases"] == 24
    ho_rc = held_out["retrieval_comparison"]
    assert ho_rc["skill_discovery"]["applicable_cases"] == 22
    assert (
        ho_rc["skill_discovery"]["top1_accuracy"]
        > ho_rc["basic_lexical_baseline"]["top1_accuracy"]
    )
    assert ho_rc["skill_discovery"]["top5_recall"] >= 0.70

    # Ambiguous subset explicitly tracked
    assert combined["ambiguous_query_subset"]["count"] == 3

    # Unsupported & security use strict applicable denominators
    unsupp = combined["unsupported_operation_rejection"]
    assert unsupp["applicable_denominator"] == 14
    assert unsupp["passed"] == 14
    assert unsupp["failed"] == 0
    assert unsupp["not_applicable"] == 178

    sec = combined["security_compliance"]
    assert sec["applicable_denominator"] == 21
    assert sec["passed"] == 21
    assert sec["failed"] == 0

    # 3. Generated code correctness tests
    cg = report["generated_code_correctness_tests"]
    assert cg["applicable_denominator"] == 18
    assert cg["passed"] == 18
    assert cg["failed"] == 0

    # Context reduction remains > 90%
    assert report["context_budget_comparison"]["context_reduction_ratio"] > 0.90


def test_f39_conceptual_and_live_states_not_inflated(tmp_path: Path) -> None:
    cases_file = tmp_path / "cases.yaml"
    cases_file.write_text(
        yaml.safe_dump(
            {
                "cases": [
                    {
                        "id": "conceptual_only",
                        "language": "en",
                        "category": "smartup_app_questions",
                        "prompt": "What is the order status lifecycle?",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    missing_ho = tmp_path / "missing_ho.yaml"
    report = run_deterministic_benchmark(ROOT, cases_path=cases_file, held_out_path=missing_ho)
    combined = report["deterministic_retrieval_and_safety"]["combined"]
    assert combined["total_cases"] == 1
    assert combined["retrieval_comparison"]["skill_discovery"]["applicable_cases"] == 0
    assert combined["unsupported_operation_rejection"]["not_applicable"] == 1
    assert combined["codegen_correctness"]["not_applicable"] == 1
    assert combined["security_compliance"]["not_applicable"] == 1
    assert report["actual_model_evaluations"]["status"] == "not_evaluated"


