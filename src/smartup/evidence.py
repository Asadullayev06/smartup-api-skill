"""Canonical verification evidence ingestion, provenance, and trusted review (F26, F33, F36).

Separates:
1. Local artifact SHA-256 integrity vs execution-time contract binding (F33).
2. Original capture metadata vs subsequent offline catalog revalidation (F33).
3. Untrusted informational observations vs HMAC-signed operator evidence approval (F36).
"""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from smartup.catalog import compute_operation_contract_hash
from smartup.models import CatalogDocument, OperationSpec, VerificationRecord
from smartup.read_verifier import OrgScopeModel, classify_org_scope_model
from smartup.security import SecurityError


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
    """Canonical F26/F33/F36 evidence record separating historical execution from revalidation."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: str = Field(min_length=1)
    operation_id: str = Field(min_length=1)
    api_origin: str = Field(min_length=1)
    http_method: str = Field(min_length=1)
    path: str = Field(min_length=1)
    api_generation: str = Field(min_length=1)
    contract_binding_status: str = Field(
        pattern=r"^(runtime_bound|historical_unbound|unexecuted)$"
    )
    request_contract_hash: str | None = None
    response_contract_hash: str | None = None
    operation_contract_hash: str | None = None
    revalidated_catalog_request_hash: str = Field(min_length=1)
    revalidated_catalog_response_hash: str = Field(min_length=1)
    revalidated_catalog_operation_hash: str = Field(min_length=1)
    source_doc_revision: str = Field(min_length=1)
    test_run_id: str = Field(min_length=1)
    executed_at: str = Field(min_length=1)
    timestamp: str = Field(min_length=1)
    artifact_file_mtime_utc: str | None = None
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
    approval_issuer: str | None = None
    approval_signature: str | None = None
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


def _canonical_evidence_approval_bytes(
    *,
    evidence_id: str,
    operation_id: str,
    api_origin: str,
    environment_category: str,
    operation_contract_hash: str,
    sanitized_artifact_digest: str,
    org_scope_model: str,
    org_scope_confidence: str,
    result_classification: str,
    review_status: str,
    reviewed_by: str,
    reviewed_at: str,
    approval_issuer: str,
) -> bytes:
    material = {
        "evidence_id": evidence_id,
        "operation_id": operation_id,
        "api_origin": api_origin.rstrip("/"),
        "environment_category": environment_category,
        "operation_contract_hash": operation_contract_hash,
        "sanitized_artifact_digest": sanitized_artifact_digest,
        "org_scope_model": org_scope_model,
        "org_scope_confidence": org_scope_confidence,
        "result_classification": result_classification,
        "review_status": review_status,
        "reviewed_by": reviewed_by,
        "reviewed_at": reviewed_at,
        "approval_issuer": approval_issuer,
    }
    return json.dumps(material, sort_keys=True, separators=(",", ":")).encode("utf-8")


@dataclass(frozen=True)
class TrustedEvidenceAuthority:
    """Trusted HMAC-SHA256 authority for operator review of runtime evidence (F36)."""

    issuer_id: str
    _signing_key: bytes
    authorized_reviewers: frozenset[str]

    def __post_init__(self) -> None:
        if not self.issuer_id.strip():
            raise SecurityError("TrustedEvidenceAuthority issuer_id must be non-empty")
        if not isinstance(self._signing_key, bytes) or len(self._signing_key) < 16:
            raise SecurityError(
                "TrustedEvidenceAuthority signing key must be at least 16 bytes"
            )
        if not self.authorized_reviewers:
            raise SecurityError(
                "TrustedEvidenceAuthority requires non-empty authorized_reviewers"
            )

    def __repr__(self) -> str:
        return (
            f"TrustedEvidenceAuthority(issuer_id={self.issuer_id!r}, signing_key='<redacted>')"
        )

    @classmethod
    def from_bootstrap_secret(
        cls,
        *,
        issuer_id: str,
        signing_key: bytes,
        authorized_reviewers: set[str] | frozenset[str],
    ) -> TrustedEvidenceAuthority:
        """Construct evidence review authority outside calling-agent control."""
        revs = frozenset(r.strip() for r in authorized_reviewers if r.strip())
        return cls(issuer_id=issuer_id.strip(), _signing_key=signing_key, authorized_reviewers=revs)

    def sign_canonical_approval(
        self,
        *,
        evidence_id: str,
        operation_id: str,
        api_origin: str,
        environment_category: str,
        operation_contract_hash: str,
        sanitized_artifact_digest: str,
        org_scope_model: str,
        org_scope_confidence: str,
        result_classification: str,
        reviewed_by: str,
        reviewed_at: str,
    ) -> str:
        rev = reviewed_by.strip()
        if rev not in self.authorized_reviewers:
            raise SecurityError("Reviewer identity is not authorized in TrustedEvidenceAuthority")
        raw = _canonical_evidence_approval_bytes(
            evidence_id=evidence_id,
            operation_id=operation_id,
            api_origin=api_origin,
            environment_category=environment_category,
            operation_contract_hash=operation_contract_hash,
            sanitized_artifact_digest=sanitized_artifact_digest,
            org_scope_model=org_scope_model,
            org_scope_confidence=org_scope_confidence,
            result_classification=result_classification,
            review_status="approved_by_reviewer",
            reviewed_by=rev,
            reviewed_at=reviewed_at,
            approval_issuer=self.issuer_id,
        )
        return hmac.new(self._signing_key, raw, hashlib.sha256).hexdigest()

    def verify_canonical_approval(self, record: CanonicalEvidenceRecord) -> list[str]:
        reasons: list[str] = []
        if record.review_status != "approved_by_reviewer":
            reasons.append("review_status must be 'approved_by_reviewer'")
        if record.approval_issuer != self.issuer_id:
            reasons.append("approval_issuer mismatch or missing")
        if not record.approval_signature:
            reasons.append("missing approval_signature")
        if not record.reviewed_by or record.reviewed_by not in self.authorized_reviewers:
            reasons.append("reviewed_by missing or not an authorized reviewer")
        if not record.reviewed_at:
            reasons.append("missing reviewed_at")
        if not record.operation_contract_hash or not record.sanitized_artifact_digest:
            reasons.append("missing bound operation_contract_hash or sanitized_artifact_digest")
        if reasons:
            return reasons
        expected = hmac.new(
            self._signing_key,
            _canonical_evidence_approval_bytes(
                evidence_id=record.evidence_id,
                operation_id=record.operation_id,
                api_origin=record.api_origin,
                environment_category=record.environment_category,
                operation_contract_hash=record.operation_contract_hash or "",
                sanitized_artifact_digest=record.sanitized_artifact_digest or "",
                org_scope_model=record.org_scope_model,
                org_scope_confidence=record.org_scope_confidence,
                result_classification=record.result_classification,
                review_status=record.review_status,
                reviewed_by=record.reviewed_by or "",
                reviewed_at=record.reviewed_at or "",
                approval_issuer=record.approval_issuer or "",
            ),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(expected, record.approval_signature or ""):
            reasons.append("canonical evidence approval_signature invalid")
        return reasons

    def sign_verification_record(
        self,
        rec: VerificationRecord,
        *,
        operation: OperationSpec,
    ) -> VerificationRecord:
        """Sign an in-catalog VerificationRecord binding operation contract and artifact."""
        if rec.review_status != "approved_by_reviewer":
            raise SecurityError("VerificationRecord review_status must be 'approved_by_reviewer'")
        if not rec.reviewed_by or rec.reviewed_by not in self.authorized_reviewers:
            raise SecurityError("VerificationRecord reviewer is not authorized")
        if not rec.reviewed_at:
            raise SecurityError("VerificationRecord reviewed_at is required")
        if rec.operation_id != operation.id:
            raise SecurityError("VerificationRecord operation_id does not match target operation")
        if not rec.contract_hash or not rec.sanitized_artifact_digest or not rec.api_origin:
            raise SecurityError(
                "VerificationRecord requires contract_hash, sanitized_artifact_digest, "
                "and api_origin"
            )
        scope_model = classify_org_scope_model(operation).value
        raw = _canonical_evidence_approval_bytes(
            evidence_id=rec.test_run_id or f"{rec.kind}:{rec.date}",
            operation_id=rec.operation_id,
            api_origin=rec.api_origin,
            environment_category=rec.environment,
            operation_contract_hash=rec.contract_hash,
            sanitized_artifact_digest=rec.sanitized_artifact_digest,
            org_scope_model=scope_model,
            org_scope_confidence=rec.org_scope_confidence or "unknown",
            result_classification=rec.outcome,
            review_status=rec.review_status,
            reviewed_by=rec.reviewed_by,
            reviewed_at=rec.reviewed_at,
            approval_issuer=self.issuer_id,
        )
        sig = hmac.new(self._signing_key, raw, hashlib.sha256).hexdigest()
        return rec.model_copy(
            update={"approval_issuer": self.issuer_id, "approval_signature": sig}
        )

    def verify_verification_record(
        self,
        rec: VerificationRecord,
        *,
        operation: OperationSpec,
    ) -> list[str]:
        reasons: list[str] = []
        if rec.review_status != "approved_by_reviewer":
            reasons.append("review_status must be 'approved_by_reviewer'")
        if rec.approval_issuer != self.issuer_id:
            reasons.append("approval_issuer mismatch or missing")
        if not rec.approval_signature:
            reasons.append("missing approval_signature")
        if not rec.reviewed_by or rec.reviewed_by not in self.authorized_reviewers:
            reasons.append("reviewed_by missing or not authorized")
        if not rec.reviewed_at:
            reasons.append("missing reviewed_at")
        if (
            rec.operation_id != operation.id
            or not rec.contract_hash
            or not rec.sanitized_artifact_digest
            or not rec.api_origin
        ):
            reasons.append("VerificationRecord missing bound contract, operation, or artifact")
        if reasons:
            return reasons
        scope_model = classify_org_scope_model(operation).value
        expected = hmac.new(
            self._signing_key,
            _canonical_evidence_approval_bytes(
                evidence_id=rec.test_run_id or f"{rec.kind}:{rec.date}",
                operation_id=rec.operation_id or "",
                api_origin=rec.api_origin or "",
                environment_category=rec.environment,
                operation_contract_hash=rec.contract_hash or "",
                sanitized_artifact_digest=rec.sanitized_artifact_digest or "",
                org_scope_model=scope_model,
                org_scope_confidence=rec.org_scope_confidence or "unknown",
                result_classification=rec.outcome,
                review_status=rec.review_status or "",
                reviewed_by=rec.reviewed_by or "",
                reviewed_at=rec.reviewed_at or "",
                approval_issuer=rec.approval_issuer or "",
            ),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(expected, rec.approval_signature or ""):
            reasons.append("VerificationRecord approval_signature invalid")
        return reasons


def _pick_latest_capture_entries(
    captures_dir: Path,
) -> dict[str, tuple[Path, dict[str, Any], dict[str, Any]]]:
    """Scan existing sanitized captures without failing if captures_dir is absent."""
    latest: dict[str, tuple[str, Path, dict[str, Any], dict[str, Any]]] = {}
    if not captures_dir.exists():
        return {}
    for artifact_path in sorted(captures_dir.glob("*.json")):
        try:
            payload = json.loads(artifact_path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            continue
        sort_key = str(
            payload.get("executed_at_utc")
            or f"mtime:{artifact_path.stat().st_mtime:020.6f}:{artifact_path.name}"
        )
        for entry in payload["results"]:
            if not isinstance(entry, dict) or "operation_id" not in entry:
                continue
            op_id = str(entry["operation_id"])
            entry_key = str(entry.get("executed_at_utc") or sort_key)
            prev = latest.get(op_id)
            if prev is None or entry_key >= prev[0]:
                latest[op_id] = (entry_key, artifact_path, payload, entry)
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
    reval_req_hash = compute_schema_component_hash(op.request_schema)
    reval_resp_hash = compute_schema_component_hash(op.response_schema)
    reval_op_hash = compute_operation_contract_hash(op)
    scope_model = classify_org_scope_model(op).value

    if capture_info is None:
        return CanonicalEvidenceRecord(
            evidence_id=f"ev-{op.id}-unavailable",
            operation_id=op.id,
            api_origin=api_origin,
            http_method=op.http_method,
            path=op.path,
            api_generation=op.api_version.value,
            contract_binding_status="unexecuted",
            request_contract_hash=None,
            response_contract_hash=None,
            operation_contract_hash=None,
            revalidated_catalog_request_hash=reval_req_hash,
            revalidated_catalog_response_hash=reval_resp_hash,
            revalidated_catalog_operation_hash=reval_op_hash,
            source_doc_revision=doc_revision,
            test_run_id="none",
            executed_at="unavailable",
            timestamp="unavailable",
            artifact_file_mtime_utc=None,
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

    raw_exec_ts = entry.get("executed_at_utc") or report_doc.get("executed_at_utc")
    exec_ts = (
        str(raw_exec_ts).strip()
        if isinstance(raw_exec_ts, str) and raw_exec_ts.strip()
        else "unrecorded_historical"
    )

    rec_req = entry.get("request_contract_hash")
    rec_resp = entry.get("response_contract_hash")
    rec_op = entry.get("operation_contract_hash")
    has_exec_hashes = (
        isinstance(rec_req, str)
        and bool(rec_req.strip())
        and isinstance(rec_resp, str)
        and bool(rec_resp.strip())
        and isinstance(rec_op, str)
        and bool(rec_op.strip())
        and exec_ts != "unrecorded_historical"
    )
    binding_status = "runtime_bound" if has_exec_hashes else "historical_unbound"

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
    if binding_status == "historical_unbound":
        authenticity = "historical_unbound_unattested_observation"
    elif auth_mode == "live_proxy":
        authenticity = "local_sanitized_proxy_artifact_unattested_without_operator_review"
    else:
        authenticity = f"local_artifact_{auth_mode}_unattested"
    env_raw = str(report_doc.get("environment", "sandbox"))
    env_cat = env_raw if env_raw in ("sandbox", "offline-mock", "production") else "sandbox"

    hist_origin = str(report_doc.get("api_origin") or api_origin)
    hist_path = str(entry.get("path") or op.path)
    hist_doc_rev = str(report_doc.get("source_doc_revision") or doc_revision)

    return CanonicalEvidenceRecord(
        evidence_id=f"ev-{op.id}-{digest[:12]}",
        operation_id=op.id,
        api_origin=hist_origin,
        http_method=op.http_method,
        path=hist_path,
        api_generation=op.api_version.value,
        contract_binding_status=binding_status,
        request_contract_hash=str(rec_req).strip() if has_exec_hashes else None,
        response_contract_hash=str(rec_resp).strip() if has_exec_hashes else None,
        operation_contract_hash=str(rec_op).strip() if has_exec_hashes else None,
        revalidated_catalog_request_hash=reval_req_hash,
        revalidated_catalog_response_hash=reval_resp_hash,
        revalidated_catalog_operation_hash=reval_op_hash,
        source_doc_revision=hist_doc_rev,
        test_run_id=str(report_doc.get("test_run_id") or f"capture-{artifact_path.stem}"),
        executed_at=exec_ts,
        timestamp=exec_ts,
        artifact_file_mtime_utc=mtime_iso,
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
            "Historical capture lacks execution-time contract hashes/timestamp; preserved as "
            "historical_unbound observation only and excluded from runtime activation."
            if binding_status == "historical_unbound"
            else (
                "Runtime-bound sanitized capture pending TrustedEvidenceAuthority operator review."
            )
        ),
    )


def ingest_captures_evidence(
    catalog: CatalogDocument,
    captures_dir: Path,
    *,
    generated_at_utc: str | None = None,
) -> CanonicalEvidenceBundle:
    """Reconcile existing sanitized captures with catalog contracts without fabrication (F33)."""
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
        "runtime_bound": sum(1 for r in records if r.contract_binding_status == "runtime_bound"),
        "historical_unbound": sum(
            1 for r in records if r.contract_binding_status == "historical_unbound"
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
            "SHA-256 artifact digests verify local integrity only; activation requires "
            "execution-time contract_binding_status='runtime_bound' and cryptographic "
            "TrustedEvidenceAuthority operator approval (F33/F36). Historical captures without "
            "execution-time contract hashes are preserved as 'historical_unbound'."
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
    """Verify execution-time contract hash binding and optional local artifact digest (F33)."""
    reasons: list[str] = []
    if record.operation_id != operation.id:
        reasons.append("operation_id mismatch")
    if record.contract_binding_status != "runtime_bound":
        reasons.append(
            f"contract_binding_status is '{record.contract_binding_status}' "
            "(execution-time contract hashes unavailable for activation)"
        )
    else:
        if record.operation_contract_hash != compute_operation_contract_hash(operation):
            reasons.append("operation_contract_hash mismatch (stale evidence)")
        if record.request_contract_hash != compute_schema_component_hash(operation.request_schema):
            reasons.append("request_contract_hash mismatch")
        if record.response_contract_hash != compute_schema_component_hash(
            operation.response_schema
        ):
            reasons.append("response_contract_hash mismatch")
    if record.revalidated_catalog_operation_hash != compute_operation_contract_hash(operation):
        reasons.append("revalidated_catalog_operation_hash mismatch (catalog drifted)")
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
    authority: TrustedEvidenceAuthority | None = None,
) -> CanonicalEvidenceRecord:
    """Apply cryptographically signed operator review after enforcing F33/F36 invariants."""
    if attestation_confirmed is not True:
        raise ValueError("Explicit attestation_confirmed=True is required to approve evidence")
    if not reviewer_id.strip() or not review_note.strip():
        raise ValueError("Non-empty reviewer_id and review_note are required")
    if authority is None:
        raise ValueError(
            "TrustedEvidenceAuthority is required for operator evidence approval (F36)"
        )
    if record.contract_binding_status != "runtime_bound":
        raise ValueError(
            f"Cannot approve '{record.contract_binding_status}' evidence for activation: "
            "execution-time contract binding is required (F33)"
        )
    if (
        record.integrity_status != "verified_local_digest"
        or not record.sanitized_artifact_digest
        or not record.operation_contract_hash
    ):
        raise ValueError(
            "Cannot approve evidence without verified sanitized artifact digest and contract hash"
        )
    if record.environment_category not in ("sandbox", "production"):
        raise ValueError(
            f"Cannot approve evidence from environment '{record.environment_category}'"
        )
    if record.result_classification != "passed":
        raise ValueError("Cannot approve non-passing evidence for activation")
    if record.org_scope_confidence in ("org_mismatch", "multi_org_leak_detected"):
        raise ValueError("Cannot approve evidence with unresolved organization-scope mismatch")
    if (
        record.org_scope_model != OrgScopeModel.COMPANY_GLOBAL_REFERENCE.value
        and record.org_scope_confidence != "confirmed_single_org"
    ):
        raise ValueError(
            "Organization-sensitive operations require confirmed_single_org isolation before "
            f"approval (got {record.org_scope_confidence!r})"
        )

    reviewed_at = datetime.now(UTC).isoformat()
    signature = authority.sign_canonical_approval(
        evidence_id=record.evidence_id,
        operation_id=record.operation_id,
        api_origin=record.api_origin,
        environment_category=record.environment_category,
        operation_contract_hash=record.operation_contract_hash,
        sanitized_artifact_digest=record.sanitized_artifact_digest,
        org_scope_model=record.org_scope_model,
        org_scope_confidence=record.org_scope_confidence,
        result_classification=record.result_classification,
        reviewed_by=reviewer_id.strip(),
        reviewed_at=reviewed_at,
    )
    return record.model_copy(
        update={
            "review_status": "approved_by_reviewer",
            "authenticity_status": "trusted_operator_signed_capture",
            "reviewed_by": reviewer_id.strip(),
            "reviewed_at": reviewed_at,
            "approval_issuer": authority.issuer_id,
            "approval_signature": signature,
            "review_notes": review_note.strip(),
        }
    )
