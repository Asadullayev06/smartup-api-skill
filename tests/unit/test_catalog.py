from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

from smartup.catalog import (
    compute_operation_contract_hash,
    compute_verification_evidence_hash,
    load_catalog,
    validate_catalog_data,
    validate_catalog_file,
)

ROOT = Path(__file__).resolve().parents[2]
CANONICAL_CATALOG = ROOT / "catalog" / "catalog.json"
SKILL_CATALOG = ROOT / "skills" / "smartup-api" / "assets" / "catalog.json"

sys.path.insert(0, str(ROOT / "skills" / "smartup-api" / "scripts"))
import validate_catalog as skill_validator  # noqa: E402


def _load_raw_catalog() -> dict:
    return json.loads(CANONICAL_CATALOG.read_text(encoding="utf-8"))


def _passing_read_evidence(op: dict) -> dict:
    rec = {
        "kind": "live-read-test",
        "date": "2026-12-20",
        "environment": "sandbox",
        "actor": "qa-bot",
        "outcome": "passed",
        "summary": "Verified read-only parity on synthetic sandbox tenant.",
        "fixture_hash": "sha256:synthetic",
        "contract_hash": compute_operation_contract_hash(op),
        "base_url": "https://app-api.smartup.online",
        "operation_id": op["id"],
        "api_origin": "https://app-api.smartup.online",
        "sanitized_artifact_digest": "a" * 64,
        "org_scope_confidence": "confirmed_single_org",
        "review_status": "approved_by_reviewer",
    }
    rec["evidence_hash"] = compute_verification_evidence_hash(rec)
    return rec


def _passing_write_evidence(op: dict) -> dict:
    rec = {
        "kind": "sandbox-write-test",
        "date": "2026-12-20",
        "environment": "sandbox",
        "actor": "qa-bot",
        "outcome": "passed",
        "summary": "Verified draft creation and read-back in isolated sandbox.",
        "fixture_hash": "sha256:synthetic",
        "contract_hash": compute_operation_contract_hash(op),
        "base_url": "https://app-api.smartup.online",
        "operation_id": op["id"],
        "api_origin": "https://app-api.smartup.online",
        "sanitized_artifact_digest": "b" * 64,
        "org_scope_confidence": "confirmed_single_org",
        "review_status": "approved_by_reviewer",
    }
    rec["evidence_hash"] = compute_verification_evidence_hash(rec)
    return rec


def test_canonical_catalog_valid() -> None:
    from smartup.catalog import ALPHA_RUNTIME_ACTIVATION_ENABLED

    assert ALPHA_RUNTIME_ACTIVATION_ENABLED is False
    assert validate_catalog_file(CANONICAL_CATALOG) == []
    doc = load_catalog(CANONICAL_CATALOG)
    assert len(doc.operations) == 98
    assert all(not op.enabled for op in doc.operations)


def test_packaged_catalog_loading_without_path_f06() -> None:
    doc = load_catalog()
    assert len(doc.operations) == 98


def test_skill_catalog_valid_and_in_sync() -> None:
    skill_data = json.loads(SKILL_CATALOG.read_text(encoding="utf-8"))
    assert skill_validator.validate(skill_data) == []
    assert len(skill_data["operations"]) == 98


def test_retired_hosts_rejected() -> None:
    for bad_host in ("https://api.smartup.online", "https://smartup.online"):
        cat = _load_raw_catalog()
        cat["base_url"] = bad_host
        assert validate_catalog_data(cat)


def test_empty_complete_rejected() -> None:
    cat = _load_raw_catalog()
    cat["inventory_complete"] = True
    cat["operations"] = []
    assert validate_catalog_data(cat)


def test_status_only_promotion_rejected() -> None:
    cat = _load_raw_catalog()
    cat["operations"][0]["verification_status"] = "live_read_tested"
    cat["operations"][0]["enabled"] = True
    assert validate_catalog_data(cat)


def test_enabled_read_requires_contract_bound_live_evidence_f05() -> None:
    cat = _load_raw_catalog()
    read_op = next(
        op for op in cat["operations"] if op["risk"] == "read" and op["official_verified"]
    )
    read_op["verification_status"] = "live_read_tested"
    read_op["live_verified"] = True
    read_op["enabled"] = True
    assert validate_catalog_data(cat)  # Missing verification_evidence

    # Unbound evidence (without contract_hash / evidence_hash) must be rejected
    unbound = _passing_read_evidence(read_op)
    unbound.pop("contract_hash")
    unbound.pop("evidence_hash")
    read_op["verification_evidence"] = [unbound]
    assert validate_catalog_data(cat)

    # F36: Missing review_status (None) must fail closed
    missing_review = _passing_read_evidence(read_op)
    missing_review.pop("review_status")
    missing_review["evidence_hash"] = compute_verification_evidence_hash(missing_review)
    read_op["verification_evidence"] = [missing_review]
    assert validate_catalog_data(cat)

    # F36: Cross-operation evidence reuse must fail
    wrong_op = _passing_read_evidence(read_op)
    wrong_op["operation_id"] = "price_type" if read_op["id"] != "price_type" else "room"
    wrong_op["evidence_hash"] = compute_verification_evidence_hash(wrong_op)
    read_op["verification_evidence"] = [wrong_op]
    assert any("cross-operation" in e for e in validate_catalog_data(cat))

    # F36: Unknown org scope on org-sensitive read must fail
    unknown_scope = _passing_read_evidence(read_op)
    unknown_scope["org_scope_confidence"] = "header_only_unverified"
    unknown_scope["evidence_hash"] = compute_verification_evidence_hash(unknown_scope)
    read_op["verification_evidence"] = [unknown_scope]
    assert validate_catalog_data(cat)

    # Properly bound, approved, scope-verified evidence passes catalog governance
    read_op["verification_evidence"] = [_passing_read_evidence(read_op)]
    assert validate_catalog_data(cat) == []

    # Mutating operation contract invalidates stale evidence
    read_op["response_schema"]["primary_collection_key"] = "mutated_key"
    assert any("contract_hash mismatch" in err for err in validate_catalog_data(cat))


def test_enabled_write_requires_controls_and_sandbox_evidence() -> None:
    cat = _load_raw_catalog()
    write_op = next(op for op in cat["operations"] if op["risk"] == "write")
    write_op["verification_status"] = "sandbox_write_tested"
    write_op["live_verified"] = True
    write_op["enabled"] = True
    write_op["verification_evidence"] = [_passing_write_evidence(write_op)]
    assert validate_catalog_data(cat)  # Missing sandbox_verified & readback_verified

    write_op["sandbox_verified"] = True
    write_op["readback_verified"] = True

    # F36: production-observed cannot substitute for mandatory sandbox-write-test
    prod_only = _passing_write_evidence(write_op)
    prod_only["kind"] = "production-observed"
    prod_only["environment"] = "production"
    prod_only["evidence_hash"] = compute_verification_evidence_hash(prod_only)
    write_op["verification_evidence"] = [prod_only]
    assert any("sandbox-write-test" in e for e in validate_catalog_data(cat))

    write_op["verification_evidence"] = [_passing_write_evidence(write_op)]
    assert validate_catalog_data(cat) == []


def test_unknown_risk_cannot_be_enabled() -> None:
    cat = _load_raw_catalog()
    op = cat["operations"][0]
    op["risk"] = "unknown"
    op["verification_status"] = "live_read_tested"
    op["live_verified"] = True
    op["enabled"] = True
    op["verification_evidence"] = [_passing_read_evidence(op)]
    assert validate_catalog_data(cat)


def test_duplicate_id_and_route_rejected() -> None:
    cat = _load_raw_catalog()
    dup = copy.deepcopy(cat["operations"][0])
    cat["operations"].append(dup)
    errs = validate_catalog_data(cat)
    assert any("duplicate operation id" in e for e in errs)
    assert any("duplicate method/path route" in e for e in errs)


def test_absolute_and_traversal_paths_rejected() -> None:
    for bad_path in ("https://example.org/x", "/x/../y", "/x//y"):
        cat = _load_raw_catalog()
        cat["operations"][0]["path"] = bad_path
        assert validate_catalog_data(cat)


def test_third_party_unsupported_cannot_be_enabled() -> None:
    cat = _load_raw_catalog()
    staff = next(op for op in cat["operations"] if op["id"] == "staff_export")
    staff["enabled"] = True
    assert validate_catalog_data(cat)
