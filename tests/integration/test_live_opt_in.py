"""Opt-in live read-only smoke test for Phase 0.2.

Skipped by default when SMARTUP_LIVE_TESTS != 1 or required credentials are unset.
Never performs writes or prints secrets.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from smartup.auth import AuthConfigurationError, load_runtime_config
from smartup.catalog import load_catalog
from smartup.read_verifier import VerificationOutcome, run_read_verification

ROOT = Path(__file__).resolve().parents[2]
CANONICAL_CATALOG = ROOT / "catalog" / "catalog.json"

LIVE_ENABLED = os.getenv("SMARTUP_LIVE_TESTS") == "1" and bool(
    os.getenv("SMARTUP_API_AUTH") or os.getenv("SMARTUP_USERNAME")
)


@pytest.mark.integration
@pytest.mark.skipif(
    not LIVE_ENABLED,
    reason="Opt-in live credentials / SMARTUP_API_AUTH unavailable",
)
def test_opt_in_live_low_volume_read_probe() -> None:
    try:
        config = load_runtime_config(require_live_opt_in=True)
    except AuthConfigurationError as exc:
        pytest.skip(f"Live config incomplete: {exc}")
    catalog = load_catalog(CANONICAL_CATALOG)
    results = run_read_verification(
        catalog,
        config,
        operation_ids=["price_type"],
        max_requests=1,
    )
    assert len(results) == 1
    assert results[0].outcome in {
        VerificationOutcome.PASSED,
        VerificationOutcome.INCONCLUSIVE,
        VerificationOutcome.BLOCKED,
    }
