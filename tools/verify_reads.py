"""CLI runner for Phase 0.2 bounded, read-only SmartUp API verification.

Never prints credentials or raw tenant data. Live execution requires explicit opt-in
environment variables (SMARTUP_LIVE_TESTS=1, SMARTUP_FILIAL_ID, and SMARTUP_API_AUTH
in proxy mode).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from smartup.auth import AuthConfigurationError, inspect_environment, load_runtime_config
from smartup.catalog import load_catalog
from smartup.read_verifier import VerificationOutcome, run_read_verification
from smartup.security import SecurityError

ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = ROOT / "catalog" / "catalog.json"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check-env",
        action="store_true",
        help="Inspect non-sensitive Phase 0.2 environment readiness and exit",
    )
    parser.add_argument(
        "--run",
        action="store_true",
        help="Execute bounded read-only verification against configured sandbox tenant",
    )
    parser.add_argument(
        "--ops",
        nargs="*",
        default=None,
        help="Optional subset of read operation IDs to check (e.g., price_type room)",
    )
    parser.add_argument(
        "--project-code-strategy",
        choices=["path", "doc_example"],
        default="path",
        help="Header project_code resolution strategy (F01)",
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
        "--output",
        type=Path,
        default=None,
        help="Optional local path (outside git) for sanitized JSON verification report",
    )
    args = parser.parse_args()

    if args.check_env or not args.run:
        diag = inspect_environment()
        print(json.dumps(diag, indent=2))
        if not args.run:
            return 0

    try:
        config = load_runtime_config(require_live_opt_in=True)
    except (AuthConfigurationError, SecurityError) as exc:
        print(f"Blocked: {exc}", file=sys.stderr)
        return 2

    catalog = load_catalog(CATALOG_PATH)
    results = run_read_verification(
        catalog,
        config,
        operation_ids=args.ops,
        project_code_strategy=args.project_code_strategy,
        max_requests=args.max_requests,
        min_remaining_quota=args.min_remaining_quota,
    )

    summary = {
        outcome.value: sum(r.outcome == outcome for r in results)
        for outcome in VerificationOutcome
    }
    report = {
        "environment": config.environment,
        "auth_mode": config.auth_mode.value,
        "project_code_strategy": args.project_code_strategy,
        "summary": summary,
        "results": [r.to_dict() for r in results],
    }

    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
