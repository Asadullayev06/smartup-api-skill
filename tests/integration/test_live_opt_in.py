"""Opt-in functional live read-only integration tests for Phase 0.2.1 (F01, F11, F20).

Skipped by default during offline pytest runs unless explicitly invoked with
``-m integration`` AND ``SMARTUP_LIVE_TESTS=1``. Never performs writes, never
uses MockTransport as live proof, and never treats blocked/inconclusive runs as passed.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from smartup.auth import AuthConfigurationError, AuthMode, load_runtime_config
from smartup.catalog import load_catalog
from smartup.read_verifier import (
    AuthOutcome,
    ErrorClassification,
    VerificationConfidence,
    VerificationOutcome,
    run_read_verification,
)

ROOT = Path(__file__).resolve().parents[2]
CANONICAL_CATALOG = ROOT / "catalog" / "catalog.json"

LIVE_ENABLED = (
    os.getenv("SMARTUP_LIVE_TESTS") == "1"
    and os.getenv("CI", "").lower() not in ("1", "true")
    and bool(os.getenv("SMARTUP_API_AUTH") or os.getenv("SMARTUP_USERNAME"))
)


@pytest.mark.integration
@pytest.mark.skipif(
    not LIVE_ENABLED,
    reason="Opt-in live credentials / SMARTUP_LIVE_TESTS=1 unavailable or running in CI",
)
def test_opt_in_live_price_type_functional_probe() -> None:
    try:
        config = load_runtime_config(require_live_opt_in=True)
    except AuthConfigurationError as exc:
        pytest.fail(f"Live configuration incomplete or unsafe: {exc}")

    catalog = load_catalog(CANONICAL_CATALOG)
    results = run_read_verification(
        catalog,
        config,
        operation_ids=["price_type"],
        project_code_strategy="doc_example",
        max_requests=1,
    )
    assert len(results) == 1
    res = results[0]

    # F20: Must prove real transport mode, never MockTransport
    expected_mode = "live_proxy" if config.auth_mode == AuthMode.PROXY else "live_basic"
    assert res.auth_transport_mode == expected_mode

    # F11: Blocked authentication/permissions must fail loudly, never pass
    assert res.outcome != VerificationOutcome.BLOCKED, (
        f"Live probe blocked: auth={res.auth_outcome}, "
        f"classification={res.error_classification}, http={res.http_status}"
    )
    assert res.auth_outcome == AuthOutcome.AUTHENTICATED.value
    assert res.error_classification == ErrorClassification.NONE.value
    assert res.http_status == 200
    assert res.envelope_valid is True

    # F13: Contract verification requires non-empty rows validated against field schema
    assert res.outcome == VerificationOutcome.PASSED, (
        f"Live probe did not achieve full contract pass: outcome={res.outcome.value}, "
        f"confidence={res.verification_confidence}, rows={res.row_count}"
    )
    assert res.field_contract_valid is True
    assert res.verification_confidence == VerificationConfidence.FULL_CONTRACT.value
