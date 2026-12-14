"""CLI runner for Phase 0.2+ bounded, read-only SmartUp API verification.

Never prints credentials, raw server errors, or tenant data. Live execution requires
explicit opt-in environment variables (SMARTUP_LIVE_TESTS=1, SMARTUP_FILIAL_ID,
SMARTUP_API_AUTH, and SMARTUP_API_AUTH_USERNAME in proxy Basic mode).

Exit codes (F12):
- 0: At least one operation verified ('passed') with 0 'failed' and 0 'blocked'.
- 1: One or more operations failed verification.
- 2: Configuration/auth error or one or more operations blocked.
- 3: Completely inconclusive or skipped run (0 passed, 0 failed, 0 blocked).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from smartup.auth import AuthConfigurationError, inspect_environment, load_runtime_config
from smartup.catalog import load_catalog
from smartup.read_verifier import (
    EndpointCheckResult,
    VerificationOutcome,
    load_org_scope_incident,
    run_read_verification,
)
from smartup.security import SecurityError

ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = ROOT / "catalog" / "catalog.json"


def compute_exit_code(results: list[EndpointCheckResult]) -> int:
    """Compute strict CLI exit code so blocked or inconclusive runs never return 0 (F12)."""
    if not results:
        return 3
    summary = {
        outcome: sum(r.outcome == outcome for r in results) for outcome in VerificationOutcome
    }
    if summary[VerificationOutcome.FAILED] > 0:
        return 1
    if summary[VerificationOutcome.BLOCKED] > 0:
        return 2
    if summary[VerificationOutcome.PASSED] == 0:
        return 3
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check-env",
        action="store_true",
        help="Inspect non-sensitive Phase 0.2 environment readiness and exit",
    )
    parser.add_argument(
        "--incident-status",
        action="store_true",
        help="Show sanitized F21 org-scope suspension status without exposing secrets or org IDs",
    )
    parser.add_argument(
        "--clear-incident",
        action="store_true",
        help="Clear persistent org-scope suspension after explicit authorized operator review",
    )
    parser.add_argument("--operator-id", default="", help="Authorized operator identifier")
    parser.add_argument(
        "--review-note", default="", help="Sanitized operator isolation review note"
    )
    parser.add_argument(
        "--confirm-isolation",
        action="store_true",
        help="Explicit attestation that account/org isolation has been verified",
    )
    parser.add_argument(
        "--run",
        action="store_true",
        help="Execute bounded read-only verification against configured sandbox tenant",
    )
    parser.add_argument(
        "--ops",
        nargs="+",
        default=None,
        help="Optional subset of read operation IDs to check (e.g., price_type room)",
    )
    parser.add_argument(
        "--project-code-strategy",
        choices=["doc_example", "path"],
        default="doc_example",
        help="Header project_code resolution strategy (default: doc_example per F19)",
    )
    parser.add_argument(
        "--max-requests",
        type=int,
        default=5,
        help="Hard request cap for this verification run (default: 5)",
    )
    parser.add_argument(
        "--min-remaining-quota",
        type=int,
        default=20,
        help="Pause automatically if limits.left_limit_quant drops to or below this floor",
    )
    parser.add_argument(
        "--allow-unknown-quota",
        action="store_true",
        help="Do not halt when an operation expecting limits omits left_limit_quant",
    )
    parser.add_argument(
        "--probe-inputs",
        type=Path,
        default=None,
        help="Optional local JSON file (outside git) mapping operation_id -> bounded filter inputs",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional local path (outside git) for sanitized JSON verification report",
    )
    args = parser.parse_args(argv)

    if args.incident_status:
        incident = load_org_scope_incident()
        payload = {"suspended": bool(incident and incident.get("suspended")), "incident": incident}
        print(json.dumps(payload, indent=2))
        return 0 if not (incident and incident.get("suspended")) else 2

    if args.clear_incident:
        print(
            "Blocked: F21 incident suspension cannot be cleared via CLI boolean/operator flags "
            "without trusted LiveAuthorizationBoundary clearance infrastructure (F32).",
            file=sys.stderr,
        )
        return 2

    if args.check_env or not args.run:
        diag = inspect_environment()
        diag["org_scope_suspended"] = bool(
            (inc := load_org_scope_incident()) and inc.get("suspended")
        )
        print(json.dumps(diag, indent=2))
        if not args.run:
            return 0

    try:
        config = load_runtime_config(require_live_opt_in=True)
        probe_inputs: dict[str, dict[str, Any]] | None = None
        if args.probe_inputs is not None:
            probe_inputs = json.loads(args.probe_inputs.read_text(encoding="utf-8"))

        catalog_path = CATALOG_PATH if CATALOG_PATH.exists() else None
        catalog = load_catalog(catalog_path)
        results = run_read_verification(
            catalog,
            config,
            operation_ids=args.ops,
            project_code_strategy=args.project_code_strategy,
            max_requests=args.max_requests,
            min_remaining_quota=args.min_remaining_quota,
            require_known_quota=not args.allow_unknown_quota,
            probe_inputs=probe_inputs,
        )
    except (AuthConfigurationError, SecurityError) as exc:
        print(f"Blocked: {exc}", file=sys.stderr)
        return 2

    from datetime import UTC, datetime

    from smartup.catalog import compute_operation_contract_hash
    from smartup.evidence import compute_schema_component_hash

    exec_ts = datetime.now(UTC).isoformat()
    ops_by_id = {op.id: op for op in catalog.operations}
    serialized_results = []
    for r in results:
        entry = r.to_dict()
        op_spec = ops_by_id.get(r.operation_id)
        if op_spec is not None:
            entry["executed_at_utc"] = exec_ts
            entry["request_contract_hash"] = compute_schema_component_hash(op_spec.request_schema)
            entry["response_contract_hash"] = compute_schema_component_hash(
                op_spec.response_schema
            )
            entry["operation_contract_hash"] = compute_operation_contract_hash(op_spec)
        serialized_results.append(entry)

    summary = {
        outcome.value: sum(r.outcome == outcome for r in results)
        for outcome in VerificationOutcome
    }
    report = {
        "executed_at_utc": exec_ts,
        "api_origin": config.base_url,
        "source_doc_revision": catalog.official_docs_release,
        "environment": config.environment,
        "auth_mode": config.auth_mode.value,
        "project_code_strategy": args.project_code_strategy,
        "summary": summary,
        "results": serialized_results,
    }

    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return compute_exit_code(results)


if __name__ == "__main__":
    raise SystemExit(main())
