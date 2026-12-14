"""Canonical verification evidence ingestion, integrity checks, and review workflow (F26).

Distinguishes local artifact integrity (SHA-256 digest verification) from authenticity
(whether an authorized live run occurred and passed trusted operator review). Never
manufactures missing evidence: unavailable artifacts are recorded explicitly as unavailable.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from smartup.catalog import compute_operation_contract_hash
from smartup.models import CatalogDocument, OperationSpec
from smartup.read_verifier import OrgScopeModel, classify_org_scope_model


def compute_schema_component_hash(schema_model: BaseModel) -> str:
    """Compute canonical SHA-256 digest of a request or response schema."""
    raw = json.dumps(
        schema_model.model_dump(mode="json", exclude_none=True),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def compute_artifact_sha256(path: Path) -> str:
    """Compute SHA-256 hex digest of a sanitized local capture artifact."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


class CanonicalEvidenceRecord(BaseModel):
    """Canonical F26 evidence record linking an operation contract to sanitized test artifacts."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: str = Field(min_length=1)
    operation_id: str = Field(min_length=1)
    api_origin: str = Field(min_length=1)
    http_method: str = Field(min_length=1)
    path: str = Field(min_length=1)
    api_generation: str = Field(min_length=1)
    request_contract_hash: str = Field(min_length=1)
    response_contract_hash: str = Field(min_length=1)
    operation_contract_hash: str = Field(min_length=1)
    source_doc_revision: str = Field(min_length=1)
    test_run_id: str = Field(min_length=1)
    timestamp: str = Field(min_length=1)
    environment_category: str = Field(
        pattern=r"^(sandbox|offline-mock|production|unexecuted)$"
    )
    auth_outcome: str = Field(min_length=1)
    org_scope_confidence: str = Field(min_length=1)
    org_scope_model: str = Field(min_length=1)
    sample_coverage: str = Field(min_length=1)
    pagination_confidence: str = Field(min_length=1)
    result_classification: str = Field(
        pattern=r"^(passed|failed|blocked|inconclusive|skipped|unavailable)$"
    )
    sanitized_artifact_name: str | None = None
    sanitized_artifact_digest: str | None = None
    integrity_status: str = Field(
        pattern=r"^(verified_local_digest|digest_mismatch|missing_artifact)$"
    )
    authenticity_status: str = Field(min_length=1)
    review_status: str = Field(
        pattern=r"^(pending_operator_review|approved_by_reviewer|rejected_org_mismatch|unavailable)$"
    )
    reviewed_by: str | None = None
    reviewed_at: str | None = None
    review_notes: str | None = None


class CanonicalEvidenceBundle(BaseModel):
    """Top-level canonical evidence registry stored in catalog/verification_evidence.json."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = 1
    generated_at_utc: str = Field(min_length=1)
    source_doc_revision: str = Field(min_length=1)
    integrity_vs_authenticity_policy: str = Field(min_length=1)
    summary: dict[str, int]
    records: list[CanonicalEvidenceRecord]


def _pick_latest_capture_entries(
    captures_dir: Path,
) -> dict[str, tuple[Path, dict[str, Any], dict[str, Any]]]:
    """Scan existing sanitized captures without failing if captures_dir is absent."""
    latest: dict[str, tuple[float, Path, dict[str, Any], dict[str, Any]]] = {}
    if not captures_dir.exists():
        return {}
    for artifact_path in sorted(captures_dir.glob("*.json")):
        try:
            payload = json.loads(artifact_path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            continue
        mtime = artifact_path.stat().st_mtime
        for entry in payload["results"]:
            if not isinstance(entry, dict) or "operation_id" not in entry:
                continue
            op_id = str(entry["operation_id"])
            prev = latest.get(op_id)
            if prev is None or mtime >= prev[0]:
                latest[op_id] = (mtime, artifact_path, payload, entry)
    return {
        op_id: (path, doc, entry) for op_id, (_, path, doc, entry) in latest.items()
    }


def _build_record_for_operation(
    op: OperationSpec,
    *,
    api_origin: str,
    doc_revision: str,
    capture_info: tuple[Path, dict[str, Any], dict[str, Any]] | None,
) -> CanonicalEvidenceRecord:
    req_hash = compute_schema_component_hash(op.request_schema)
    resp_hash = compute_schema_component_hash(op.response_schema)
    op_hash = compute_operation_contract_hash(op)
    scope_model = classify_org_scope_model(op).value

    if capture_info is None:
        return CanonicalEvidenceRecord(
            evidence_id=f"ev-{op.id}-unavailable",
            operation_id=op.id,
            api_origin=api_origin,
            http_method=op.http_method,
            path=op.path,
            api_generation=op.api_version.value,
            request_contract_hash=req_hash,
            response_contract_hash=resp_hash,
            operation_contract_hash=op_hash,
            source_doc_revision=doc_revision,
            test_run_id="none",
            timestamp="unavailable",
            environment_category="unexecuted",
            auth_outcome="not_executed",
            org_scope_confidence="unknown",
            org_scope_model=scope_model,
            sample_coverage="no_sanitized_artifact_available",
            pagination_confidence="not_evaluated",
            result_classification="unavailable",
            sanitized_artifact_name=None,
            sanitized_artifact_digest=None,
            integrity_status="missing_artifact",
            authenticity_status="no_live_artifact_present",
            review_status="unavailable",
            review_notes=(
                "No sanitized runtime capture exists on disk; unavailable operations remain "
                "unverified and disabled."
            ),
        )

    artifact_path, report_doc, entry = capture_info
    digest = compute_artifact_sha256(artifact_path)
    mtime_iso = datetime.fromtimestamp(artifact_path.stat().st_mtime, tz=UTC).isoformat()
    outcome = str(entry.get("outcome", "unavailable"))
    if outcome not in ("passed", "failed", "blocked", "inconclusive", "skipped"):
        outcome = "unavailable"
    row_count = entry.get("row_count")
    if row_count is None:
        sample_cov = "rows_sampled=none"
    elif row_count == 0:
        sample_cov = "rows_sampled=0(empty_window)"
    else:
        sample_cov = f"rows_sampled={row_count}"

    err_cls = str(entry.get("error_classification", "none"))
    org_conf = str(entry.get("org_scope_confidence", "unknown"))
    review_status = (
        "rejected_org_mismatch"
        if (
            err_cls == "org_scope_mismatch"
            or org_conf in ("org_mismatch", "multi_org_leak_detected")
        )
        else "pending_operator_review"
    )
    auth_mode = str(entry.get("auth_transport_mode", "unknown"))
    authenticity = (
        "local_sanitized_proxy_artifact_unattested_without_operator_review"
        if auth_mode == "live_proxy"
        else f"local_artifact_{auth_mode}_unattested"
    )
    env_raw = str(report_doc.get("environment", "sandbox"))
    env_cat = env_raw if env_raw in ("sandbox", "offline-mock", "production") else "sandbox"

    return CanonicalEvidenceRecord(
        evidence_id=f"ev-{op.id}-{digest[:12]}",
        operation_id=op.id,
        api_origin=api_origin,
        http_method=op.http_method,
        path=op.path,
        api_generation=op.api_version.value,
        request_contract_hash=req_hash,
        response_contract_hash=resp_hash,
        operation_contract_hash=op_hash,
        source_doc_revision=doc_revision,
        test_run_id=f"capture-{artifact_path.stem}",
        timestamp=mtime_iso,
        environment_category=env_cat,
        auth_outcome=str(entry.get("auth_outcome", "unknown")),
        org_scope_confidence=org_conf,
        org_scope_model=scope_model,
        sample_coverage=sample_cov,
        pagination_confidence=str(entry.get("pagination_observed") or "not_evaluated"),
        result_classification=outcome,
        sanitized_artifact_name=artifact_path.name,
        sanitized_artifact_digest=digest,
        integrity_status="verified_local_digest",
        authenticity_status=authenticity,
        review_status=review_status,
        review_notes=(
            "Ingested from local sanitized Phase 0.2.1 capture; local SHA-256 verifies file "
            "integrity only and does not replace operator org-isolation clearance."
        ),
    )


def ingest_captures_evidence(
    catalog: CatalogDocument,
    captures_dir: Path,
    *,
    generated_at_utc: str | None = None,
) -> CanonicalEvidenceBundle:
    """Reconcile existing sanitized captures with catalog contracts without fabrication."""
    latest = _pick_latest_capture_entries(captures_dir)
    doc_rev = catalog.official_docs_release or "21.09.2026"
    records = [
        _build_record_for_operation(
            op,
            api_origin=catalog.base_url,
            doc_revision=doc_rev,
            capture_info=latest.get(op.id),
        )
        for op in catalog.operations
    ]
    summary: dict[str, int] = {
        "total_operations": len(records),
        "artifacts_ingested": sum(
            1 for r in records if r.integrity_status == "verified_local_digest"
        ),
        "artifacts_unavailable": sum(
            1 for r in records if r.integrity_status == "missing_artifact"
        ),
        "passed": sum(1 for r in records if r.result_classification == "passed"),
        "inconclusive": sum(1 for r in records if r.result_classification == "inconclusive"),
        "blocked": sum(1 for r in records if r.result_classification == "blocked"),
        "failed": sum(1 for r in records if r.result_classification == "failed"),
        "skipped": sum(1 for r in records if r.result_classification == "skipped"),
        "unavailable": sum(1 for r in records if r.result_classification == "unavailable"),
    }
    ts = generated_at_utc or datetime.now(UTC).isoformat()
    return CanonicalEvidenceBundle(
        generated_at_utc=ts,
        source_doc_revision=doc_rev,
        integrity_vs_authenticity_policy=(
            "SHA-256 artifact digests verify local integrity only; authenticity requires "
            "authenticated live proxy transport metadata and explicit trusted operator review."
        ),
        summary=summary,
        records=records,
    )


def verify_evidence_integrity(
    record: CanonicalEvidenceRecord,
    operation: OperationSpec,
    *,
    captures_dir: Path | None = None,
) -> tuple[bool, list[str]]:
    """Verify contract hash binding and optional local artifact digest against catalog."""
    reasons: list[str] = []
    if record.operation_id != operation.id:
        reasons.append("operation_id mismatch")
    if record.operation_contract_hash != compute_operation_contract_hash(operation):
        reasons.append("operation_contract_hash mismatch (stale evidence)")
    if record.request_contract_hash != compute_schema_component_hash(operation.request_schema):
        reasons.append("request_contract_hash mismatch")
    if record.response_contract_hash != compute_schema_component_hash(operation.response_schema):
        reasons.append("response_contract_hash mismatch")
    if (
        captures_dir is not None
        and record.sanitized_artifact_name is not None
        and record.sanitized_artifact_digest is not None
    ):
        artifact_path = captures_dir / record.sanitized_artifact_name
        if not artifact_path.exists():
            reasons.append("referenced sanitized artifact missing")
        elif compute_artifact_sha256(artifact_path) != record.sanitized_artifact_digest:
            reasons.append("sanitized artifact SHA-256 digest mismatch")
    return (len(reasons) == 0, reasons)


def approve_evidence_record(
    record: CanonicalEvidenceRecord,
    *,
    reviewer_id: str,
    review_note: str,
    attestation_confirmed: bool,
) -> CanonicalEvidenceRecord:
    """Apply trusted human review approval after verifying preconditions (F26)."""
    if attestation_confirmed is not True:
        raise ValueError("Explicit attestation_confirmed=True is required to approve evidence")
    if not reviewer_id.strip() or not review_note.strip():
        raise ValueError("Non-empty reviewer_id and review_note are required")
    if record.integrity_status != "verified_local_digest":
        raise ValueError("Cannot approve evidence without a verified sanitized artifact digest")
    if record.result_classification != "passed":
        raise ValueError("Cannot approve non-passing evidence for activation")
    if record.org_scope_confidence in ("org_mismatch", "multi_org_leak_detected"):
        raise ValueError("Cannot approve evidence with unresolved organization-scope mismatch")
    if record.org_scope_model not in (
        OrgScopeModel.COMPANY_GLOBAL_REFERENCE.value,
        OrgScopeModel.ORG_SCOPED_ECHOED.value,
    ) and record.org_scope_confidence == "header_only_unverified":
        raise ValueError(
            "Header-only org scope on branch-scoped endpoint requires explicit single-org "
            "isolation verification before activation approval"
        )
    return record.model_copy(
        update={
            "review_status": "approved_by_reviewer",
            "authenticity_status": "operator_reviewed_capture",
            "reviewed_by": reviewer_id.strip(),
            "reviewed_at": datetime.now(UTC).isoformat(),
            "review_notes": review_note.strip(),
        }
    )
