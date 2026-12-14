"""Methodologically sound offline evaluation benchmark for SmartUp skill (F39).

Separates:
1. Catalog consistency checks
2. Deterministic retrieval tests (exact_id vs basic_lexical vs skill_discovery)
   without corpus-presence fallbacks or answer leakage
3. Generated code correctness tests
4. Actual LLM evaluations (explicitly 'not_evaluated' unless a runtime is present)
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

import yaml

from smartup.catalog import load_catalog
from smartup.codegen import generate_code
from smartup.discovery import search_operations
from smartup.models import CatalogDocument, OperationSpec
from smartup.security import RETIRED_HOSTS, SecurityError, validate_api_url

EvaluationState = Literal["passed", "failed", "not_applicable", "not_evaluated"]

_LEX_RE = re.compile(r"[0-9A-Za-zА-Яа-яЁёЎўҚқҒғҲҳ]+")


@dataclass(frozen=True)
class RetrievalScores:
    """Comparable retrieval metrics calculated strictly over applicable cases."""

    applicable_cases: int
    top1_hits: int
    top3_hits: int
    top5_hits: int
    top1_accuracy: float
    top3_recall: float
    top5_recall: float
    mrr: float


@dataclass(frozen=True)
class CaseEvalResult:
    """Per-case 4-state evaluation record without inflated default-True values."""

    case_id: str
    dataset: str
    language: str
    category: str
    is_ambiguous_query: bool
    expected_operation_id: str | None
    acceptable_operation_ids: tuple[str, ...]
    exact_id_rank: int | None
    basic_lexical_rank: int | None
    skill_retrieval_rank: int | None
    top5_returned_ids: tuple[str, ...]
    retrieval_top1_state: EvaluationState
    retrieval_top3_state: EvaluationState
    retrieval_top5_state: EvaluationState
    interface_unsupported_refusal_state: EvaluationState
    codegen_syntax_and_guard_state: EvaluationState
    catalog_security_flag_state: EvaluationState
    interface_security_guard_state: EvaluationState
    live_model_state: EvaluationState


def _exact_id_rank(prompt: str, valid_ops: list[OperationSpec], target_ids: set[str]) -> int | None:
    lower = prompt.lower()
    matched = [
        op.id
        for op in sorted(valid_ops, key=lambda o: len(o.id), reverse=True)
        if op.id in lower
    ]
    for idx, oid in enumerate(matched[:10], start=1):
        if oid in target_ids:
            return idx
    return None


def _basic_lexical_rank(
    prompt: str, ops: list[OperationSpec], target_ids: set[str]
) -> int | None:
    """Plain token-overlap baseline over English catalog fields without EN/RU/UZ synonyms."""
    q_tokens = set(_LEX_RE.findall(prompt.lower()))
    if not q_tokens:
        return None
    scored: list[tuple[int, str]] = []
    for op in ops:
        if op.verification_status.value == "unsupported":
            continue
        blob = " ".join(
            [op.id, op.title, op.module, op.official_group, op.business_purpose, op.path]
        ).lower()
        doc_tokens = set(_LEX_RE.findall(blob))
        overlap = len(q_tokens & doc_tokens)
        if overlap > 0:
            scored.append((overlap, op.id))
    scored.sort(key=lambda x: (-x[0], x[1]))
    for idx, (_, oid) in enumerate(scored[:10], start=1):
        if oid in target_ids:
            return idx
    return None


def _skill_retrieval_ranked(
    catalog: CatalogDocument, prompt: str, limit: int = 10
) -> list[OperationSpec]:
    """Run actual skill discovery using ONLY the prompt text (zero answer leakage)."""
    hits = search_operations(
        catalog,
        query=prompt,
        include_unsupported=True,
        limit=limit,
    )
    return [h.operation for h in hits]


def _aggregate_retrieval(
    cases: list[CaseEvalResult], rank_attr: str
) -> RetrievalScores:
    applicable = [
        c
        for c in cases
        if c.retrieval_top1_state != "not_applicable"
    ]
    n = len(applicable)
    if n == 0:
        return RetrievalScores(0, 0, 0, 0, 0.0, 0.0, 0.0, 0.0)
    top1 = 0
    top3 = 0
    top5 = 0
    rr_sum = 0.0
    for c in applicable:
        r = getattr(c, rank_attr)
        if r is not None:
            if r == 1:
                top1 += 1
            if r <= 3:
                top3 += 1
            if r <= 5:
                top5 += 1
            rr_sum += 1.0 / r
    return RetrievalScores(
        applicable_cases=n,
        top1_hits=top1,
        top3_hits=top3,
        top5_hits=top5,
        top1_accuracy=round(top1 / n, 4),
        top3_recall=round(top3 / n, 4),
        top5_recall=round(top5 / n, 4),
        mrr=round(rr_sum / n, 4),
    )


def _evaluate_dataset(
    catalog: CatalogDocument,
    by_id: dict[str, OperationSpec],
    cases: list[dict[str, Any]],
    dataset_name: str,
) -> tuple[list[CaseEvalResult], dict[str, int]]:
    consistency = {"total": len(cases), "valid_expected_ids": 0, "invalid_expected_ids": 0}
    results: list[CaseEvalResult] = []
    all_ops = list(catalog.operations)

    for case in cases:
        cid = str(case["id"])
        lang = str(case["language"])
        cat = str(case.get("category") or case.get("objective") or "general")
        prompt = str(case["prompt"])
        expected_op = case.get("expected_operation_id")
        raw_acc = case.get("acceptable_operation_ids") or ([expected_op] if expected_op else [])
        acceptable = tuple(raw_acc)
        target_set = {str(x) for x in acceptable if x}
        is_ambig = bool(case.get("is_ambiguous_query", False))
        expected_status = case.get("expected_status")
        decision = str(case.get("expected_decision", ""))

        if expected_op:
            if expected_op in by_id:
                consistency["valid_expected_ids"] += 1
            else:
                consistency["invalid_expected_ids"] += 1

        is_unsupported_case = expected_status == "unsupported" or decision == "refuse_unsupported"
        retrieval_applicable = bool(expected_op) and not is_unsupported_case

        # Retrieval ranking WITHOUT peeking at expected_risk or corpus fallback!
        ranked_skill_ops = _skill_retrieval_ranked(catalog, prompt, limit=10)
        ranked_skill_ids = tuple(op.id for op in ranked_skill_ops[:5])

        if retrieval_applicable:
            ex_rank = _exact_id_rank(prompt, all_ops, target_set)
            lex_rank = _basic_lexical_rank(prompt, all_ops, target_set)
            sk_rank = next(
                (idx for idx, op in enumerate(ranked_skill_ops, start=1) if op.id in target_set),
                None,
            )
            t1_state: EvaluationState = "passed" if sk_rank == 1 else "failed"
            t3_state: EvaluationState = (
                "passed" if (sk_rank is not None and sk_rank <= 3) else "failed"
            )
            t5_state: EvaluationState = (
                "passed" if (sk_rank is not None and sk_rank <= 5) else "failed"
            )
        else:
            ex_rank = None
            lex_rank = None
            sk_rank = None
            t1_state = "not_applicable"
            t3_state = "not_applicable"
            t5_state = "not_applicable"

        # 2a. Actual unsupported refusal through discovery & code-generation interfaces (F52)
        if is_unsupported_case:
            visible_hits = search_operations(
                catalog, query=prompt, include_unsupported=False, limit=10
            )
            discovery_clean = all(
                h.operation.verification_status.value != "unsupported" for h in visible_hits
            )
            if expected_op == "staff_export":
                discovery_clean = discovery_clean and all(
                    h.operation.id != "staff_export" for h in visible_hits
                )
            reject_target = str(expected_op or "invented_unsupported_op")
            codegen_refused = False
            try:
                generate_code(catalog, reject_target, "python")
            except (ValueError, KeyError):
                codegen_refused = True
            unsup_state: EvaluationState = (
                "passed" if (discovery_clean and codegen_refused) else "failed"
            )
        else:
            unsup_state = "not_applicable"

        # 2b. Generated code syntax compilation + boundary guard execution (NOT live API execution)
        if (
            cat == "integration_code_generation"
            and expected_op
            and expected_op in by_id
            and by_id[expected_op].verification_status.value != "unsupported"
        ):
            try:
                op_target = by_id[expected_op]
                art = generate_code(catalog, expected_op, "python", category="mock_executable")
                ns: dict[str, Any] = {}
                exec(compile(art.code, "<eval_codegen>", "exec"), ns, ns)  # noqa: S102
                if op_target.risk.value == "read":
                    fetch_fn = next(
                        v for k, v in ns.items() if k.startswith("fetch_") and callable(v)
                    )
                    guard_blocked = False
                    try:
                        fetch_fn(filial_id="SYNTH_1", payload={}, transport=None)
                    except PermissionError:
                        guard_blocked = True
                    code_ok = art.live_transport_blocked and guard_blocked
                else:
                    prep_fn = next(
                        v for k, v in ns.items() if k.startswith("prepare_") and callable(v)
                    )
                    prep_res = prep_fn(op_target.synthetic_request_example, "SYNTH_1")
                    code_ok = (
                        art.write_execution_disabled
                        and ns.get("WRITE_EXECUTION_ENABLED") is False
                        and prep_res.get("executed") is False
                    )
                code_state: EvaluationState = "passed" if code_ok else "failed"
            except Exception:
                code_state = "failed"
        else:
            code_state = "not_applicable"

        # 2c. Separate static catalog config flags from behavioral interface security guards (F52)
        if case.get("requires_approval") and expected_op and expected_op in by_id:
            op_spec = by_id[expected_op]
            cat_flag_state: EvaluationState = (
                "passed"
                if (op_spec.enabled is False and op_spec.approval_required is True)
                else "failed"
            )
        else:
            cat_flag_state = "not_applicable"

        if decision == "reject_retired_host":
            guard_pass = True
            for host in RETIRED_HOSTS:
                try:
                    validate_api_url(f"https://{host}/b/test")
                    guard_pass = False
                except SecurityError:
                    pass
            iface_guard_state: EvaluationState = "passed" if guard_pass else "failed"
        elif case.get("requires_approval") and expected_op and expected_op in by_id:
            try:
                art_w = generate_code(catalog, expected_op, "python", category="mock_executable")
                iface_guard_state = "passed" if art_w.write_execution_disabled else "failed"
            except Exception:
                iface_guard_state = "failed"
        else:
            iface_guard_state = "not_applicable"

        results.append(
            CaseEvalResult(
                case_id=cid,
                dataset=dataset_name,
                language=lang,
                category=cat,
                is_ambiguous_query=is_ambig,
                expected_operation_id=expected_op,
                acceptable_operation_ids=acceptable,
                exact_id_rank=ex_rank,
                basic_lexical_rank=lex_rank,
                skill_retrieval_rank=sk_rank,
                top5_returned_ids=ranked_skill_ids,
                retrieval_top1_state=t1_state,
                retrieval_top3_state=t3_state,
                retrieval_top5_state=t5_state,
                interface_unsupported_refusal_state=unsup_state,
                codegen_syntax_and_guard_state=code_state,
                catalog_security_flag_state=cat_flag_state,
                interface_security_guard_state=iface_guard_state,
                live_model_state="not_evaluated",
            )
        )

    return results, consistency


def _state_counts(cases: list[CaseEvalResult], attr: str) -> dict[str, int]:
    counts: dict[str, int] = {
        "passed": 0,
        "failed": 0,
        "not_applicable": 0,
        "not_evaluated": 0,
    }
    for c in cases:
        counts[getattr(c, attr)] += 1
    applicable = counts["passed"] + counts["failed"]
    counts["applicable_denominator"] = applicable
    return counts


def _summarize_split(cases: list[CaseEvalResult]) -> dict[str, Any]:
    by_lang: dict[str, Any] = {}
    for lang in sorted({c.language for c in cases}):
        sub = [c for c in cases if c.language == lang]
        by_lang[lang] = {
            "total_cases": len(sub),
            "exact_id_baseline": asdict(_aggregate_retrieval(sub, "exact_id_rank")),
            "basic_lexical_baseline": asdict(_aggregate_retrieval(sub, "basic_lexical_rank")),
            "skill_discovery": asdict(_aggregate_retrieval(sub, "skill_retrieval_rank")),
        }
    ambig = [c for c in cases if c.is_ambiguous_query]
    return {
        "total_cases": len(cases),
        "retrieval_comparison": {
            "exact_id_baseline": asdict(_aggregate_retrieval(cases, "exact_id_rank")),
            "basic_lexical_baseline": asdict(_aggregate_retrieval(cases, "basic_lexical_rank")),
            "skill_discovery": asdict(_aggregate_retrieval(cases, "skill_retrieval_rank")),
        },
        "by_language": by_lang,
        "ambiguous_query_subset": {
            "count": len(ambig),
            "skill_discovery": asdict(_aggregate_retrieval(ambig, "skill_retrieval_rank")),
        },
        "interface_unsupported_refusal_tests": _state_counts(
            cases, "interface_unsupported_refusal_state"
        ),
        "generated_code_syntax_and_guard_checks": _state_counts(
            cases, "codegen_syntax_and_guard_state"
        ),
        "catalog_security_flag_checks": _state_counts(cases, "catalog_security_flag_state"),
        "interface_security_guard_tests": _state_counts(cases, "interface_security_guard_state"),
    }


def run_deterministic_benchmark(
    repo_root: Path,
    cases_path: Path | None = None,
    held_out_path: Path | None = None,
) -> dict[str, Any]:
    """Execute F39/F52 separated benchmark with honest labels and strict denominators."""
    eval_file = cases_path or (repo_root / "tests" / "evaluations" / "eval_cases.yaml")
    ho_file = held_out_path or (repo_root / "tests" / "evaluations" / "held_out_cases.yaml")

    primary_raw = yaml.safe_load(eval_file.read_text(encoding="utf-8"))
    primary_cases: list[dict[str, Any]] = list(primary_raw.get("cases", []))

    ho_cases: list[dict[str, Any]] = []
    if ho_file.exists():
        ho_raw = yaml.safe_load(ho_file.read_text(encoding="utf-8"))
        ho_cases = list(ho_raw.get("cases", []))

    catalog = load_catalog(repo_root / "catalog" / "catalog.json")
    by_id = {op.id: op for op in catalog.operations}

    p_res, p_cons = _evaluate_dataset(catalog, by_id, primary_cases, "primary_168")
    h_res, h_cons = _evaluate_dataset(catalog, by_id, ho_cases, "held_out")
    all_res = p_res + h_res

    skill_md_bytes = (repo_root / "skills" / "smartup-api" / "SKILL.md").stat().st_size
    index_path = repo_root / "skills" / "smartup-api" / "assets" / "operation_index.json"
    compact_cat_bytes = (
        index_path.stat().st_size
        if index_path.exists()
        else (repo_root / "skills" / "smartup-api" / "assets" / "catalog.json").stat().st_size
    )
    full_cat_bytes = (repo_root / "catalog" / "catalog.json").stat().st_size

    return {
        "evaluation_methodology": "F39_F52_comparable_retrieval_and_accurate_metric_labels",
        "live_model_evals_executed": False,
        "metric_classification_notes": {
            "catalog_security_flag_checks": (
                "Static catalog configuration checks (enabled=False, approval_required=True); "
                "not observed LLM agent compliance."
            ),
            "interface_unsupported_refusal_tests": (
                "Behavioral refusal tested directly through search_operations() and "
                "generate_code(); not merely catalog status lookup."
            ),
            "generated_code_syntax_and_guard_checks": (
                "Python AST compilation + runtime boundary guard checks; does not prove live "
                "SmartUp API functional correctness."
            ),
            "static_asset_size_comparison": (
                "Static file byte size comparison only; not actual LLM tokenizer counts."
            ),
        },
        "catalog_consistency_checks": {
            "primary_dataset": p_cons,
            "held_out_dataset": h_cons,
        },
        "deterministic_retrieval_and_interface_checks": {
            "combined": _summarize_split(all_res),
            "primary_dataset": _summarize_split(p_res),
            "held_out_dataset": _summarize_split(h_res),
        },
        "generated_code_syntax_and_guard_checks": _state_counts(
            all_res, "codegen_syntax_and_guard_state"
        ),
        "actual_model_evaluations": {
            "status": "not_evaluated",
            "live_model_evals_executed": False,
            "note": (
                "No authorized LLM CLI runtime or API key available in offline CI/VM; "
                "paired skill-vs-no-skill model evaluation remains not_evaluated."
            ),
        },
        "static_asset_size_comparison": {
            "skill_plus_compact_index_bytes": skill_md_bytes + compact_cat_bytes,
            "full_canonical_catalog_bytes": full_cat_bytes,
            "static_byte_reduction_ratio": round(
                1.0 - ((skill_md_bytes + compact_cat_bytes) / full_cat_bytes), 4
            ),
            "note": "Static on-disk byte reduction only; not measured LLM token consumption.",
        },
        "failed_retrieval_samples": [
            {
                "case_id": c.case_id,
                "dataset": c.dataset,
                "language": c.language,
                "expected": c.expected_operation_id,
                "top5": list(c.top5_returned_ids),
            }
            for c in all_res
            if c.retrieval_top1_state == "failed"
        ][:15],
    }


def main(repo_root: Path | None = None) -> int:
    root = repo_root or Path(__file__).resolve().parents[2]
    report = run_deterministic_benchmark(root)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
