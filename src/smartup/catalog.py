"""Catalog schema, lifecycle, and governance validation for SmartUp API."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from pydantic import ValidationError

from smartup.models import (
    CatalogDocument,
    OperationRisk,
    OperationSpec,
    SourceKind,
    VerificationRecord,
    VerificationStatus,
)
from smartup.resources import get_packaged_resource_path
from smartup.security import DEFAULT_BASE_URL, RETIRED_HOSTS, SecurityError, validate_api_url

ALPHA_RUNTIME_ACTIVATION_ENABLED = False

_LIVE_ENABLED_STATUSES = {
    VerificationStatus.LIVE_READ_TESTED,
    VerificationStatus.SANDBOX_WRITE_TESTED,
    VerificationStatus.PRODUCTION_OBSERVED,
}
_LIVE_EVIDENCE_KINDS = {"live-read-test", "sandbox-write-test", "production-observed"}
_WRITE_EVIDENCE_KINDS = {"sandbox-write-test"}


def compute_operation_contract_hash(operation: OperationSpec | dict[str, Any]) -> str:
    """Compute deterministic SHA-256 digest of an operation's API contract (F05)."""
    spec = (
        operation
        if isinstance(operation, OperationSpec)
        else OperationSpec.model_validate(operation)
    )
    op_dict = spec.model_dump(mode="json")
    material = {
        "id": op_dict["id"],
        "path": op_dict["path"],
        "http_method": op_dict["http_method"],
        "api_version": op_dict["api_version"],
        "required_authentication": op_dict["required_authentication"],
        "request_schema": op_dict["request_schema"],
        "response_schema": op_dict["response_schema"],
    }
    serialized = json.dumps(material, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def compute_verification_evidence_hash(record: VerificationRecord | dict[str, Any]) -> str:
    """Compute deterministic SHA-256 digest over a verification evidence record (F05)."""
    rec = (
        record
        if isinstance(record, VerificationRecord)
        else VerificationRecord.model_validate(record)
    )
    rec_dict = rec.model_dump(mode="json")
    material = {
        "kind": rec_dict["kind"],
        "date": rec_dict["date"],
        "environment": rec_dict["environment"],
        "actor": rec_dict["actor"],
        "outcome": rec_dict["outcome"],
        "summary": rec_dict["summary"],
        "fixture_hash": rec_dict.get("fixture_hash"),
        "contract_hash": rec_dict.get("contract_hash"),
        "base_url": rec_dict.get("base_url"),
        "operation_id": rec_dict.get("operation_id"),
        "api_origin": rec_dict.get("api_origin"),
        "sanitized_artifact_digest": rec_dict.get("sanitized_artifact_digest"),
        "org_scope_confidence": rec_dict.get("org_scope_confidence"),
        "review_status": rec_dict.get("review_status"),
    }
    serialized = json.dumps(material, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _validate_relative_path(path: str) -> str | None:
    if not re.fullmatch(r"/[A-Za-z0-9_.$:/-]+", path):
        return "invalid relative path characters"
    if "//" in path:
        return "double slash not allowed in path"
    if any(seg in (".", "..") for seg in path.split("/")):
        return "path traversal segment not allowed"
    return None


def validate_operation_activation(
    op: OperationSpec,
    *,
    prefix: str = "",
    environment: str | None = None,
    require_enabled: bool = False,
    evidence_authority: Any = None,
    require_signed_evidence: bool = False,
    allow_runtime_activation: bool = True,
) -> list[str]:
    """Validate provenance, contract binding, org scope, and F36 trusted evidence."""
    from smartup.read_verifier import OrgScopeModel, classify_org_scope_model

    errors: list[str] = []
    source_kinds = {src.source_kind for src in op.evidence_sources}
    if SourceKind.OFFICIAL_DOCUMENTATION in source_kinds and not op.official_verified:
        errors.append(prefix + "official documentation present but official_verified is false")
    if op.official_verified and SourceKind.OFFICIAL_DOCUMENTATION not in source_kinds:
        errors.append(
            prefix + "official_verified=true requires an official-documentation source"
        )

    if (
        source_kinds == {SourceKind.THIRD_PARTY_IMPLEMENTATION}
        and (
            op.enabled
            or op.verification_status
            not in (VerificationStatus.DISCOVERED, VerificationStatus.UNSUPPORTED)
        )
    ):
        errors.append(
            prefix
            + "third-party-only candidate must remain disabled ("
            "status 'discovered' or 'unsupported')"
        )

    expected_contract_hash = compute_operation_contract_hash(op)
    scope_model = classify_org_scope_model(op)

    for rec in op.verification_evidence:
        if rec.contract_hash is not None and rec.contract_hash != expected_contract_hash:
            errors.append(
                prefix
                + "verification_evidence contract_hash mismatch (stale or unbound evidence)"
            )
        if (
            rec.evidence_hash is not None
            and rec.evidence_hash != compute_verification_evidence_hash(rec)
        ):
            errors.append(
                prefix + "verification_evidence evidence_hash mismatch (tampered record)"
            )
        if rec.operation_id is not None and rec.operation_id != op.id:
            errors.append(
                prefix + "verification_evidence operation_id mismatch (cross-operation reuse)"
            )

    def _is_bound_passing_live(
        rec: VerificationRecord,
        kinds: set[str],
        contract_hash: str = expected_contract_hash,
    ) -> bool:
        if rec.environment not in ("sandbox", "production"):
            return False
        if environment == "production" and rec.environment != "production":
            return False
        if rec.review_status != "approved_by_reviewer":
            return False
        if rec.operation_id != op.id:
            return False
        if not rec.api_origin or rec.api_origin.rstrip("/") != DEFAULT_BASE_URL.rstrip("/"):
            return False
        if not rec.sanitized_artifact_digest:
            return False
        if (
            scope_model != OrgScopeModel.COMPANY_GLOBAL_REFERENCE
            and rec.org_scope_confidence != "confirmed_single_org"
        ):
            return False
        if evidence_authority is not None:
            if evidence_authority.verify_verification_record(rec, operation=op):
                return False
        elif require_signed_evidence:
            return False
        return (
            rec.kind in kinds
            and rec.outcome == "passed"
            and bool(rec.fixture_hash)
            and rec.contract_hash == contract_hash
            and rec.evidence_hash == compute_verification_evidence_hash(rec)
        )

    check_activation = op.enabled or require_enabled
    if check_activation:
        if not allow_runtime_activation:
            errors.append(
                prefix
                + "runtime operation activation is disabled in v0.3.0-alpha pending trusted "
                "activation infrastructure (F36)"
            )
        if op.risk == OperationRisk.UNKNOWN:
            errors.append(prefix + "unknown risk operation cannot be enabled")
        if not op.enabled:
            errors.append(prefix + "operation is disabled")
        if op.verification_status not in _LIVE_ENABLED_STATUSES:
            errors.append(
                prefix
                + f"status '{op.verification_status.value}' cannot be enabled "
                "without live/sandbox status"
            )
        if not op.official_verified or not op.live_verified:
            errors.append(
                prefix
                + "enabled operation requires official_verified=true and live_verified=true"
            )
        live_records = [
            rec
            for rec in op.verification_evidence
            if _is_bound_passing_live(rec, _LIVE_EVIDENCE_KINDS)
        ]
        if not live_records:
            errors.append(
                prefix
                + "enabled operation requires approved, contract-bound, scope-verified "
                "live/sandbox verification_evidence record"
            )
        if op.risk in (OperationRisk.WRITE, OperationRisk.DESTRUCTIVE):
            if not (op.approval_required and op.sandbox_verified and op.readback_verified):
                errors.append(
                    prefix
                    + "write/destructive enabled operation requires approval_required, "
                    "sandbox_verified, and readback_verified"
                )
            write_records = [
                rec
                for rec in op.verification_evidence
                if _is_bound_passing_live(rec, _WRITE_EVIDENCE_KINDS)
            ]
            if not write_records:
                errors.append(
                    prefix
                    + "write/destructive enabled operation requires approved, contract-bound "
                    "sandbox-write-test evidence (production-observed cannot substitute)"
                )

    if op.verification_status in _LIVE_ENABLED_STATUSES:
        has_matching_record = any(
            _is_bound_passing_live(rec, _LIVE_EVIDENCE_KINDS)
            for rec in op.verification_evidence
        )
        if not has_matching_record:
            errors.append(
                prefix
                + f"verification_status '{op.verification_status.value}' requires "
                "approved contract-bound live/sandbox evidence in verification_evidence"
            )

    return errors


def validate_catalog_data(
    data: Any,
    *,
    schema_path: Path | None = None,
) -> list[str]:
    """Validate raw catalog JSON against JSON Schema, Pydantic models, and governance rules."""
    errors: list[str] = []
    try:
        resolved_schema = schema_path or get_packaged_resource_path("catalog.schema.json")
    except FileNotFoundError as exc:
        errors.append(str(exc))
        resolved_schema = None

    if resolved_schema is not None:
        if resolved_schema.exists():
            schema = json.loads(resolved_schema.read_text(encoding="utf-8"))
            validator = Draft202012Validator(schema)
            for err in sorted(validator.iter_errors(data), key=lambda e: list(e.path)):
                loc = ".".join(str(p) for p in err.path) or "<root>"
                errors.append(f"schema error at {loc}: {err.message}")
        else:
            errors.append(f"missing schema file: {resolved_schema}")

    if not isinstance(data, dict):
        return errors or ["catalog must be a JSON object"]

    try:
        catalog = CatalogDocument.model_validate(data)
    except ValidationError as exc:
        for item in exc.errors():
            loc = ".".join(str(p) for p in item["loc"])
            errors.append(f"model error at {loc}: {item['msg']}")
        return errors

    if catalog.base_url != DEFAULT_BASE_URL:
        errors.append(f"unexpected API host '{catalog.base_url}'; expected '{DEFAULT_BASE_URL}'")
    try:
        validate_api_url(catalog.base_url)
    except SecurityError as exc:
        errors.append(str(exc))

    for retired in RETIRED_HOSTS:
        if catalog.base_url.rstrip("/").endswith(f"://{retired}"):
            errors.append(f"retired host '{retired}' cannot be default base_url")

    seen_ids: set[str] = set()
    seen_routes: set[tuple[str, str]] = set()

    for idx, op in enumerate(catalog.operations):
        prefix = f"operation {idx} ({op.id}): "
        if op.id in seen_ids:
            errors.append(prefix + "duplicate operation id")
        seen_ids.add(op.id)

        path_err = _validate_relative_path(op.path)
        if path_err:
            errors.append(prefix + path_err)

        route = (op.http_method, op.path)
        if route in seen_routes:
            errors.append(prefix + "duplicate method/path route")
        seen_routes.add(route)

        errors.extend(validate_operation_activation(op, prefix=prefix))

    return errors


def load_catalog(path: Path | None = None) -> CatalogDocument:
    """Load and validate a catalog file (or packaged catalog if path is omitted)."""
    resolved = path if path is not None else get_packaged_resource_path("catalog.json")
    raw = json.loads(resolved.read_text(encoding="utf-8"))
    errors = validate_catalog_data(raw)
    if errors:
        raise ValueError("Invalid catalog:\n" + "\n".join(errors))
    return CatalogDocument.model_validate(raw)


def validate_catalog_file(path: Path) -> list[str]:
    """Read a JSON catalog file and return validation error messages (empty if valid)."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    return validate_catalog_data(raw)
