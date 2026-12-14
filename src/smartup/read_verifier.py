"""Bounded, read-only live verification harness for SmartUp API Phase 0.2+.

Implements F11-F22 safeguards:
- F11: Separates auth success, contract validation, blocked access, and inconclusive data.
- F13: Validates actual response rows against hierarchical field-level contracts.
- F14: Uses explicitly reviewed, endpoint-specific bounded probe definitions (blocks unbounded).
- F15: Verifies organizational routing and detects multi-org leaks or mismatches.
- F16: Enforces live opt-in and sandbox invariants inside the library itself.
- F17: Never puts raw server error text, usernames, org IDs, or records in reports.
- F18: Halts on auth errors, denials, redirects, org mismatches, quota/rate limits, 5xx.
- F19: Prefers documented project_code header values ('doc_example') by default.
- F20: Distinguishes MockTransport from real Antigravity proxy Basic Auth.
- F21: Persists fail-closed local org-scope incident lock on mismatch across runs/processes.
- F22: Tracks 10 independent verification dimensions and separates global vs org-scoped refs.
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import time
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from smartup.auth import (
    AuthMode,
    LiveAuthorizationBoundary,
    LiveVerificationAuthorization,
    SharedIncidentStateStore,
    SmartUpRuntimeConfig,
)
from smartup.contracts import validate_response_contract
from smartup.models import CatalogDocument, OperationRisk, OperationSpec
from smartup.security import (
    DEFAULT_BASE_URL,
    SecurityError,
    sanitize_error_message,
    validate_api_url,
)


class VerificationOutcome(StrEnum):
    """Per-endpoint verification result classification."""

    PASSED = "passed"
    FAILED = "failed"
    BLOCKED = "blocked"
    SKIPPED = "skipped"
    INCONCLUSIVE = "inconclusive"


class AuthOutcome(StrEnum):
    """Separated authentication outcome (F11)."""

    AUTHENTICATED = "authenticated"
    UNAUTHENTICATED = "unauthenticated"
    FORBIDDEN = "forbidden"
    UNKNOWN = "unknown"
    NOT_EXECUTED = "not_executed"


class ErrorClassification(StrEnum):
    """Sanitized, identifier-free error classifications (F17)."""

    NONE = "none"
    HTTP_REDIRECT = "http_redirect"
    AUTH_UNAUTHENTICATED = "auth_unauthenticated"
    AUTH_FORBIDDEN = "auth_forbidden"
    ACCESS_DENIED_TEXT = "access_denied_text"
    RATE_LIMITED = "rate_limited"
    APP_ERROR_JSON = "app_error_json"
    NON_JSON_RESPONSE = "non_json_response"
    INVALID_JSON_TYPE = "invalid_json_type"
    MISSING_ENVELOPE_KEY = "missing_envelope_key"
    INVALID_COLLECTION_TYPE = "invalid_collection_type"
    FIELD_SCHEMA_MISMATCH = "field_schema_mismatch"
    ORG_SCOPE_MISMATCH = "org_scope_mismatch"
    QUOTA_UNKNOWN_OR_LOW = "quota_unknown_or_low"
    HTTP_CLIENT_ERROR = "http_client_error"
    HTTP_SERVER_ERROR = "http_server_error"
    TRANSPORT_ERROR = "transport_error"
    PROBE_BLOCKED = "probe_blocked"
    SKIPPED_BY_HALT = "skipped_by_halt"


class OrgScopeConfidence(StrEnum):
    """Organizational routing / isolation confidence level (F15)."""

    CONFIRMED_SINGLE_ORG = "confirmed_single_org"
    CONSISTENT_SINGLE_ORG_UNCONFIRMED_ID = "consistent_single_org_unconfirmed_id"
    HEADER_ONLY_UNVERIFIED = "header_only_unverified"
    MULTI_ORG_LEAK_DETECTED = "multi_org_leak_detected"
    ORG_MISMATCH = "org_mismatch"
    UNKNOWN = "unknown"


class OrgScopeModel(StrEnum):
    """Official organizational scope taxonomy separating global refs from filial data (F22)."""

    COMPANY_GLOBAL_REFERENCE = "company_global_reference"
    MULTI_FILIAL_COMPANY_STREAM = "multi_filial_company_stream"
    ORG_SCOPED_ECHOED = "org_scoped_echoed"
    ORG_SCOPED_HEADER_ONLY = "org_scoped_header_only"
    UNKNOWN = "unknown"


class VerificationConfidence(StrEnum):
    """Confidence separating envelope checks from full field-level verification (F11, F13)."""

    FULL_CONTRACT = "full_contract"
    ENVELOPE_ONLY = "envelope_only"
    INCONCLUSIVE_EMPTY_ROWS = "inconclusive_empty_rows"
    INCONCLUSIVE_MISSING_CONTRACT = "inconclusive_missing_contract"
    BLOCKED = "blocked"
    FAILED = "failed"
    SKIPPED = "skipped"


class ProbeBlockedError(SecurityError):
    """Raised when safe bounded request parameters cannot be constructed (F14)."""


class OrgScopeSuspensionError(SecurityError):
    """Raised when persistent organization-scope incident lock suspends live checks (F21)."""


_COMPANY_GLOBAL_REF_OPS: frozenset[str] = frozenset(
    {
        "price_type",
        "inventory",
        "product_group",
        "producer",
        "service_export",
        "legal_person",
        "natural_person",
        "persons_group_export",
        "return_reason_export",
        "v2_inventory_list",
        "v2_legal_person_list",
        "v2_natural_person_list",
        "v2_person_group_list",
        "v2_person_type_list",
        "v2_product_group_list",
        "v2_product_type_list",
    }
)

_MULTI_FILIAL_STREAM_OPS: frozenset[str] = frozenset(
    {
        "v2_order_list",
        "v2_order_products_list",
    }
)


def resolve_incident_state_path(path: Path | None = None) -> Path:
    """Resolve private local path (never inside git-tracked directories) for F21 lock."""
    if path is not None:
        return path
    env_override = os.environ.get("SMARTUP_INCIDENT_STATE_PATH", "").strip()
    if env_override:
        return Path(env_override)
    return Path.home() / ".cache" / "smartup-api-skill" / "org_scope_incident_lock.json"


@contextmanager
def _incident_file_lock(state_path: Path) -> Iterator[None]:
    """Cross-platform (Win/Linux/macOS) lock via stdlib SQLite BEGIN IMMEDIATE (F31)."""
    state_path.parent.mkdir(parents=True, exist_ok=True)
    lock_db = state_path.with_name(f"{state_path.name}.lock.sqlite")
    conn = sqlite3.connect(str(lock_db), timeout=30.0, isolation_level=None)
    if os.name == "posix":
        with suppress(OSError):
            os.chmod(lock_db, 0o600)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield
            if conn.in_transaction:
                conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()


def _atomic_write_json(target: Path, payload: dict[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".incident_", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        if os.name == "posix":
            with suppress(OSError):
                os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, target)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def load_org_scope_incident(path: Path | None = None) -> dict[str, Any] | None:
    """Read persisted sanitized organization-scope incident marker, failing closed on corruption."""
    state_path = resolve_incident_state_path(path)
    if not state_path.exists():
        return None
    with _incident_file_lock(state_path):
        if not state_path.exists():
            return None
        try:
            data = json.loads(state_path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return {"suspended": True, "corrupt_state": True}
        return data if isinstance(data, dict) else {"suspended": True, "corrupt_state": True}


def assert_no_org_scope_suspension(path: Path | None = None) -> None:
    """Fail closed if an unresolved organization-scope mismatch incident is active (F21/F31)."""
    state_path = resolve_incident_state_path(path)
    if not state_path.exists():
        return
    with _incident_file_lock(state_path):
        if not state_path.exists():
            return
        try:
            data = json.loads(state_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise OrgScopeSuspensionError(
                "Live verification suspended: private incident marker unreadable "
                "(operator review required before clearing)"
            ) from exc
        if not isinstance(data, dict) or data.get("suspended") is not False:
            incident_id = (
                str(data.get("incident_id", "unknown")) if isinstance(data, dict) else "unknown"
            )
            op_id = (
                str(data.get("operation_id", "unknown")) if isinstance(data, dict) else "unknown"
            )
            raise OrgScopeSuspensionError(
                f"Live verification suspended (incident_id={incident_id}, operation_id={op_id}); "
                "explicit authorized operator clearance required before resumption"
            )


def record_org_scope_incident(
    *,
    operation_id: str,
    path: str,
    classification: str,
    auth_transport_mode: str,
    notes: str,
    incident_state_path: Path | None = None,
    shared_incident_store: SharedIncidentStateStore | None = None,
) -> dict[str, Any]:
    """Persist a sanitized fail-closed org-scope suspension marker in private local state (F21)."""
    state_path = resolve_incident_state_path(incident_state_path)
    incident: dict[str, Any] = {
        "schema_version": 1,
        "suspended": True,
        "incident_id": f"ORG-INC-{uuid.uuid4().hex[:12].upper()}",
        "recorded_at_utc": datetime.now(UTC).isoformat(),
        "operation_id": operation_id,
        "path": path,
        "classification": classification,
        "assessment": (
            "potential_org_scope_mismatch_pending_investigation; "
            "not_confirmed_unauthorized_disclosure"
        ),
        "auth_transport_mode": auth_transport_mode,
        "sanitized_summary": sanitize_error_message(notes),
        "investigation_status": "pending_operator_review",
    }
    with _incident_file_lock(state_path):
        _atomic_write_json(state_path, incident)
    if shared_incident_store is not None:
        shared_incident_store.record_incident(incident)
    return incident


def clear_org_scope_suspension(
    *,
    operator_id: str,
    review_note: str,
    isolation_confirmed: bool,
    live_authorization: LiveVerificationAuthorization | None = None,
    live_auth_boundary: LiveAuthorizationBoundary | None = None,
    environment: str = "sandbox",
    api_origin: str = DEFAULT_BASE_URL,
    filial_id: str = "",
    incident_state_path: Path | None = None,
    shared_incident_store: SharedIncidentStateStore | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Clear F21 org-scope suspension only via trusted LiveAuthorizationBoundary clearance (F32)."""
    if isolation_confirmed is not True:
        raise OrgScopeSuspensionError(
            "Refusing to clear suspension: isolation_confirmed must be explicitly True"
        )
    if not operator_id.strip() or not review_note.strip():
        raise OrgScopeSuspensionError(
            "Refusing to clear suspension: operator_id and review_note are required"
        )
    if live_authorization is None or live_auth_boundary is None:
        raise OrgScopeSuspensionError(
            "Refusing to clear suspension: trusted LiveAuthorizationBoundary and signed "
            "LiveVerificationAuthorization are required (F32)"
        )
    try:
        live_auth_boundary.verify_authorization(
            live_authorization,
            environment=environment,
            api_origin=api_origin,
            filial_id=filial_id,
            now=now,
        )
    except SecurityError as exc:
        raise OrgScopeSuspensionError(f"Live clearance rejected: {exc}") from exc
    if live_authorization.operator_id != operator_id.strip():
        raise OrgScopeSuspensionError(
            "Refusing to clear suspension: operator_id does not match signed authorization"
        )

    state_path = resolve_incident_state_path(incident_state_path)
    with _incident_file_lock(state_path):
        existing: dict[str, Any] = {}
        if state_path.exists():
            try:
                loaded = json.loads(state_path.read_text(encoding="utf-8"))
            except (ValueError, OSError) as exc:
                raise OrgScopeSuspensionError(
                    "Refusing to clear unreadable or corrupt incident state"
                ) from exc
            if not isinstance(loaded, dict):
                raise OrgScopeSuspensionError("Refusing to clear corrupt incident state")
            existing = loaded
        updated = {
            **existing,
            "suspended": False,
            "investigation_status": "cleared_by_authorized_operator",
            "cleared_at_utc": datetime.now(UTC).isoformat(),
            "cleared_by": operator_id.strip(),
            "clearance_authorization_id": live_authorization.authorization_id,
            "operator_review_note": sanitize_error_message(review_note.strip()),
        }
        _atomic_write_json(state_path, updated)
    if shared_incident_store is not None:
        shared_incident_store.clear_incident(updated)
    return updated


@dataclass(frozen=True)
class BoundedProbeSpec:
    """Explicitly reviewed bounded probe definition for one read operation (F14)."""

    operation_id: str
    mode: str
    required_inputs: tuple[str, ...] = ()
    description: str = ""


_MODIFIED_1D_OPS: tuple[str, ...] = (
    "order_export",
    "return_export",
    "visit_export",
    "cross_organizational_movement_export",
    "internal_movement_export",
    "stocktaking_export",
    "write_off_export",
    "return_to_suppliers_export",
    "receipts_to_warehouse_export",
    "purchase_export",
    "warehouse_export",
    "cashin",
    "cash_operations_export",
    "bank_statements_export",
    "equipment_movement_export",
    "equipment_request_export",
    "logistics",
    "inventory",
    "service_export",
    "product_group",
    "producer",
    "legal_person",
    "natural_person",
    "persons_group_export",
    "room",
    "robot_export",
    "contract",
    "return_reason_export",
    "displays_export",
    "planned_visits_export",
    "planograms_export",
    "price_tags_export",
    "shelf_shares_export",
)

_CURSOR_LIST_1_OPS: tuple[str, ...] = (
    "v2_order_list",
    "v2_inventory_list",
    "v2_legal_person_list",
    "v2_natural_person_list",
    "v2_person_group_list",
    "v2_person_type_list",
    "v2_product_group_list",
    "v2_product_type_list",
)

BOUNDED_PROBE_REGISTRY: dict[str, BoundedProbeSpec] = {
    "price_type": BoundedProbeSpec(
        operation_id="price_type",
        mode="offset_limit_1",
        description="Offset/limit pagination bounded to limit=1, offset=0",
    ),
    "equipment_balance_export": BoundedProbeSpec(
        operation_id="equipment_balance_export",
        mode="offset_limit_1",
        description="Offset/limit pagination bounded to limit=1, offset=0",
    ),
    "v2_action_export": BoundedProbeSpec(
        operation_id="v2_action_export",
        mode="offset_limit_1",
        description="Offset/limit pagination bounded to limit=1, offset=0",
    ),
    "v2_order_v3_export": BoundedProbeSpec(
        operation_id="v2_order_v3_export",
        mode="page_number_modified_1d",
        description="Page 1 + 1-day modified_on window",
    ),
    "visit_aggregated_export": BoundedProbeSpec(
        operation_id="visit_aggregated_export",
        mode="visit_aggregated_1d",
        required_inputs=("filial_id",),
        description="1-day DD/MM/YYYY range scoped to configured filial_id",
    ),
    "marking_code_export": BoundedProbeSpec(
        operation_id="marking_code_export",
        mode="marking_code_bounded",
        required_inputs=("deal_id",),
        description="Requires explicit deal_id + limit=1, offset=0",
    ),
    "extra_cost_export": BoundedProbeSpec(
        operation_id="extra_cost_export",
        mode="filial_code_modified_1d",
        required_inputs=("filial_code",),
        description="Requires explicit filial_code + 1-day modified_on window",
    ),
    "balance": BoundedProbeSpec(
        operation_id="balance",
        mode="filial_code_date_1d",
        required_inputs=("filial_code",),
        description="Requires explicit filial_code + 1-day begin_date/end_date",
    ),
    "inventory_balance_export_by_currency": BoundedProbeSpec(
        operation_id="inventory_balance_export_by_currency",
        mode="filial_code_date_1d",
        required_inputs=("filial_code",),
        description="Requires explicit filial_code + 1-day begin_date/end_date",
    ),
    "product_price": BoundedProbeSpec(
        operation_id="product_price",
        mode="product_price_bounded",
        required_inputs=("price_type_codes",),
        description="Requires explicit non-empty bounded price_type_codes list",
    ),
    "v2_order_products_list": BoundedProbeSpec(
        operation_id="v2_order_products_list",
        mode="order_products_bounded",
        required_inputs=("deal_ids",),
        description="Requires explicit non-empty bounded deal_ids list",
    ),
    "v2_reconciliation_act_export": BoundedProbeSpec(
        operation_id="v2_reconciliation_act_export",
        mode="reconciliation_1d",
        required_inputs=("person_code", "currency_code"),
        description="Requires explicit person_code, currency_code, and 1-day ISO range",
    ),
    "v2_inventory_balance_export": BoundedProbeSpec(
        operation_id="v2_inventory_balance_export",
        mode="inventory_balance_v2_bounded",
        required_inputs=("warehouse_code", "inventory_kind"),
        description="Requires explicit warehouse_code and inventory_kind",
    ),
    **{
        op_id: BoundedProbeSpec(
            operation_id=op_id,
            mode="modified_1d",
            description="1-day modified_on window (dd.mm.yyyy 00:00:00..23:59:59)",
        )
        for op_id in _MODIFIED_1D_OPS
    },
    **{
        op_id: BoundedProbeSpec(
            operation_id=op_id,
            mode="cursor_header_limit_1",
            description="Empty body explicitly bounded by HTTP header limit=1",
        )
        for op_id in _CURSOR_LIST_1_OPS
    },
}


@dataclass(frozen=True)
class EndpointCheckResult:
    """Sanitized verification result containing zero tenant rows, IDs, errors, or credentials."""

    operation_id: str
    path: str
    api_version: str
    project_code_used: str
    outcome: VerificationOutcome
    http_status: int | None
    latency_ms: int | None
    row_count: int | None
    has_limits_object: bool | None
    left_limit_quant: int | None
    envelope_keys: list[str]
    notes: str
    auth_outcome: str = AuthOutcome.UNKNOWN.value
    error_classification: str = ErrorClassification.NONE.value
    envelope_valid: bool | None = None
    field_contract_available: bool = False
    field_contract_valid: bool | None = None
    field_validation_errors: list[str] = field(default_factory=list)
    org_scope_confidence: str = OrgScopeConfidence.UNKNOWN.value
    org_scope_model: str = OrgScopeModel.UNKNOWN.value
    pagination_observed: str | None = None
    verification_confidence: str = VerificationConfidence.FAILED.value
    auth_transport_mode: str = "unknown"
    limits_has_limit: str | None = None
    dimensions: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["outcome"] = self.outcome.value
        return data


def classify_org_scope_model(operation: OperationSpec) -> OrgScopeModel:
    """Classify whether an endpoint is global company reference or org-scoped (F22)."""
    if operation.id in _COMPANY_GLOBAL_REF_OPS:
        return OrgScopeModel.COMPANY_GLOBAL_REFERENCE
    if operation.id in _MULTI_FILIAL_STREAM_OPS:
        return OrgScopeModel.MULTI_FILIAL_COMPANY_STREAM
    has_org_field = False

    def _has_org(fields: list[Any]) -> bool:
        for f in fields:
            if f.name in ("filial_id", "filial_code"):
                return True
            if f.children and _has_org(f.children):
                return True
            if f.items and f.items.children and _has_org(f.items.children):
                return True
        return False

    has_org_field = _has_org(operation.response_schema.fields)
    if has_org_field:
        return OrgScopeModel.ORG_SCOPED_ECHOED
    if operation.risk == OperationRisk.READ:
        return OrgScopeModel.ORG_SCOPED_HEADER_ONLY
    return OrgScopeModel.UNKNOWN


def compute_verification_dimensions(
    operation: OperationSpec,
    result: EndpointCheckResult,
) -> dict[str, str]:
    """Compute all 10 independent F22 verification dimensions without collapsing them."""
    scope_model = classify_org_scope_model(operation)

    if result.http_status == 200:
        http_dim = "ok_200"
    elif result.http_status is None:
        http_dim = (
            "transport_error"
            if result.error_classification == ErrorClassification.TRANSPORT_ERROR.value
            else "not_executed"
        )
    elif 300 <= result.http_status < 400:
        http_dim = "redirect_blocked"
    elif result.http_status >= 500:
        http_dim = "server_error"
    else:
        http_dim = "client_error"

    if result.envelope_valid is True:
        env_dim = "valid"
    elif result.envelope_valid is False:
        env_dim = "invalid"
    else:
        env_dim = "not_evaluated"

    if result.field_contract_valid is True:
        field_dim = "passed"
    elif result.field_contract_valid is False:
        field_dim = "failed"
    elif result.verification_confidence == VerificationConfidence.INCONCLUSIVE_EMPTY_ROWS.value:
        field_dim = "inconclusive_empty"
    elif (
        result.verification_confidence
        == VerificationConfidence.INCONCLUSIVE_MISSING_CONTRACT.value
        or not result.field_contract_available
    ):
        field_dim = "missing_contract"
    else:
        field_dim = "not_evaluated"

    if result.error_classification == ErrorClassification.PROBE_BLOCKED.value:
        req_dim = "probe_blocked"
    elif result.http_status is not None or (
        result.error_classification == ErrorClassification.TRANSPORT_ERROR.value
    ):
        req_dim = "bounded_spec_validated"
    else:
        req_dim = "not_evaluated"

    def _has_unknown_presence(fields: list[Any]) -> bool:
        for f in fields:
            if f.required == "unknown":
                return True
            if f.children and _has_unknown_presence(f.children):
                return True
        return False

    if not operation.response_schema.fields:
        comp_dim = "missing"
    elif _has_unknown_presence(operation.response_schema.fields):
        comp_dim = "partial_unknowns"
    elif operation.official_verified:
        comp_dim = "source_reconciled"
    else:
        comp_dim = "unreconciled"

    org_dim = f"{scope_model.value}:{result.org_scope_confidence}"

    if result.error_classification == ErrorClassification.PROBE_BLOCKED.value:
        pag_dim = "unbounded_blocked"
    elif result.row_count == 0:
        pag_dim = "window_empty"
    elif result.pagination_observed and "has_more=True" in result.pagination_observed:
        pag_dim = "cursor_only_first_page"
    elif result.pagination_observed:
        pag_dim = "single_page_verified"
    else:
        pag_dim = "not_evaluated"

    if result.outcome == VerificationOutcome.PASSED:
        biz_dim = "semantics_documented_live_sample_only"
    elif result.outcome == VerificationOutcome.INCONCLUSIVE:
        biz_dim = "inconclusive"
    else:
        biz_dim = "unverified"

    if result.auth_outcome == AuthOutcome.FORBIDDEN.value:
        perm_dim = "forbidden"
    elif result.auth_outcome == AuthOutcome.UNAUTHENTICATED.value:
        perm_dim = "unauthenticated"
    elif result.auth_outcome == AuthOutcome.AUTHENTICATED.value:
        perm_dim = "authorized"
    else:
        perm_dim = "unknown"

    return {
        "authentication": result.auth_outcome,
        "http_transport": http_dim,
        "response_envelope": env_dim,
        "sampled_field_validation": field_dim,
        "request_contract": req_dim,
        "response_contract_completeness": comp_dim,
        "organization_scope": org_dim,
        "pagination_completeness": pag_dim,
        "business_semantics": biz_dim,
        "permissions": perm_dim,
    }


def _finalize_check_result(
    operation: OperationSpec,
    result: EndpointCheckResult,
) -> EndpointCheckResult:
    scope_model = classify_org_scope_model(operation).value
    dims = compute_verification_dimensions(operation, result)
    return EndpointCheckResult(
        operation_id=result.operation_id,
        path=result.path,
        api_version=result.api_version,
        project_code_used=result.project_code_used,
        outcome=result.outcome,
        http_status=result.http_status,
        latency_ms=result.latency_ms,
        row_count=result.row_count,
        has_limits_object=result.has_limits_object,
        left_limit_quant=result.left_limit_quant,
        envelope_keys=result.envelope_keys,
        notes=result.notes,
        auth_outcome=result.auth_outcome,
        error_classification=result.error_classification,
        envelope_valid=result.envelope_valid,
        field_contract_available=result.field_contract_available,
        field_contract_valid=result.field_contract_valid,
        field_validation_errors=result.field_validation_errors,
        org_scope_confidence=result.org_scope_confidence,
        org_scope_model=scope_model,
        pagination_observed=result.pagination_observed,
        verification_confidence=result.verification_confidence,
        auth_transport_mode=result.auth_transport_mode,
        limits_has_limit=result.limits_has_limit,
        dimensions=dims,
    )


def path_project_code(path: str) -> str:
    """Extract SmartUp project segment from '/b/<project>/...'."""
    parts = path.strip("/").split("/")
    if len(parts) >= 2 and parts[0] == "b":
        return parts[1]
    return "trade"


def resolve_project_code(
    operation: OperationSpec,
    *,
    strategy: str = "doc_example",
) -> str:
    """Choose project_code header ('doc_example' preferred per F19, or 'path')."""
    if strategy in ("doc_example", "documented"):
        return operation.required_authentication.headers.get("project_code") or path_project_code(
            operation.path
        )
    if strategy == "path":
        return path_project_code(operation.path)
    raise ValueError(f"Unknown project_code strategy: {strategy!r}")


def build_bounded_read_payload(
    operation: OperationSpec,
    *,
    timezone_name: str = "Asia/Tashkent",
    reference_now: datetime | None = None,
    filial_id: str | None = None,
    filial_code: str | None = None,
    probe_inputs: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Build an explicitly reviewed, bounded read payload or raise ProbeBlockedError (F14)."""
    spec = BOUNDED_PROBE_REGISTRY.get(operation.id)
    if spec is None:
        raise ProbeBlockedError(
            f"Operation '{operation.id}' lacks an explicitly reviewed bounded probe definition"
        )

    inputs: dict[str, Any] = dict(probe_inputs or {})
    if filial_id and "filial_id" not in inputs:
        inputs["filial_id"] = filial_id
    if filial_code and "filial_code" not in inputs:
        inputs["filial_code"] = filial_code

    missing = [k for k in spec.required_inputs if not inputs.get(k)]
    if missing:
        raise ProbeBlockedError(
            f"Operation '{operation.id}' blocked: missing safe bound input(s) {missing}"
        )

    tz = ZoneInfo(timezone_name)
    now = reference_now.astimezone(tz) if reference_now else datetime.now(tz)
    start = (now - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    end = start.replace(hour=23, minute=59, second=59)

    dotted_start = start.strftime("%d.%m.%Y %H:%M:%S")
    dotted_end = end.strftime("%d.%m.%Y %H:%M:%S")
    dotted_day = start.strftime("%d.%m.%Y")

    extra_headers: dict[str, str] = {}
    body: dict[str, Any] = {}

    if spec.mode == "offset_limit_1":
        body = {"limit": 1, "offset": 0}
        if inputs.get("filial_code") and "filial_code" in operation.request_schema.root_keys:
            body["filial_code"] = str(inputs["filial_code"])
        return body, extra_headers

    if spec.mode == "cursor_header_limit_1":
        extra_headers["limit"] = "1"
        return {}, extra_headers

    if spec.mode == "visit_aggregated_1d":
        slash_day = start.strftime("%d/%m/%Y")
        raw_fid = str(inputs["filial_id"]).strip()
        fid_val: int | str = int(raw_fid) if raw_fid.isdigit() else raw_fid
        return {
            "from": slash_day,
            "to": slash_day,
            "filial_id": fid_val,
        }, extra_headers

    req_field_types = {f.name: f.type for f in operation.request_schema.fields}
    mod_type = req_field_types.get("begin_modified_on", "date(dd.mm.yyyy hh24:mi:ss)")
    if mod_type in ("date(dd.mm.yyyy)", "date"):
        mod_start, mod_end = dotted_day, dotted_day
    elif mod_type == "date(dd.mm.yyyy hh24:mi:ss.ff)":
        mod_start, mod_end = f"{dotted_start}.000", f"{dotted_end}.000"
    else:
        mod_start, mod_end = dotted_start, dotted_end

    if spec.mode == "modified_1d":
        body = {"begin_modified_on": mod_start, "end_modified_on": mod_end}
        if inputs.get("filial_code") and "filial_code" in operation.request_schema.root_keys:
            body["filial_code"] = str(inputs["filial_code"])
        return body, extra_headers

    if spec.mode == "page_number_modified_1d":
        body = {
            "page_number": 1,
            "begin_modified_on": mod_start,
            "end_modified_on": mod_end,
        }
        if inputs.get("filial_code") and "filial_code" in operation.request_schema.root_keys:
            body["filial_code"] = str(inputs["filial_code"])
        return body, extra_headers

    if spec.mode == "marking_code_bounded":
        return {"deal_id": inputs["deal_id"], "limit": 1, "offset": 0}, extra_headers

    if spec.mode == "filial_code_modified_1d":
        return {
            "filial_code": str(inputs["filial_code"]),
            "begin_modified_on": mod_start,
            "end_modified_on": mod_end,
        }, extra_headers

    if spec.mode == "filial_code_date_1d":
        return {
            "filial_code": str(inputs["filial_code"]),
            "begin_date": dotted_day,
            "end_date": dotted_day,
        }, extra_headers

    if spec.mode == "product_price_bounded":
        codes = inputs["price_type_codes"]
        if not isinstance(codes, list) or not codes:
            raise ProbeBlockedError("product_price requires non-empty price_type_codes list")
        return {"price_type_codes": [str(codes[0])]}, extra_headers

    if spec.mode == "order_products_bounded":
        deal_ids = inputs["deal_ids"]
        if not isinstance(deal_ids, list) or not deal_ids:
            raise ProbeBlockedError("v2_order_products_list requires non-empty deal_ids list")
        return {"deal_ids": [deal_ids[0]]}, extra_headers

    if spec.mode == "reconciliation_1d":
        return {
            "person_code": str(inputs["person_code"]),
            "currency_code": str(inputs["currency_code"]),
            "begin_date": start.strftime("%Y-%m-%dT%H:%M:%S"),
            "end_date": end.strftime("%Y-%m-%dT%H:%M:%S"),
        }, extra_headers

    if spec.mode == "inventory_balance_v2_bounded":
        return {
            "warehouse_code": str(inputs["warehouse_code"]),
            "inventory_kind": str(inputs["inventory_kind"]),
        }, extra_headers

    raise ProbeBlockedError(f"Unsupported bounded probe mode '{spec.mode}'")


def _extract_has_limit(payload: dict[str, Any]) -> str | None:
    limits = payload.get("limits")
    if not isinstance(limits, dict):
        return None
    raw = limits.get("has_limit")
    if isinstance(raw, str) and raw.strip():
        return raw.strip().upper()
    return None


def _extract_left_limit(payload: dict[str, Any]) -> int | None:
    import math
    import re
    from decimal import Decimal, InvalidOperation

    limits = payload.get("limits")
    if not isinstance(limits, dict):
        return None
    raw = limits.get("left_limit_quant")
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float):
        return math.floor(raw) if math.isfinite(raw) else None
    if isinstance(raw, str):
        stripped = raw.strip()
        if not re.fullmatch(r"-?\d+(?:\.\d+)?", stripped):
            return None
        try:
            dec = Decimal(stripped)
        except InvalidOperation:
            return None
        return math.floor(dec) if dec.is_finite() else None
    return None


def _assess_org_scope(
    rows: list[Any],
    *,
    expected_filial_id: str | None = None,
    expected_filial_code: str | None = None,
) -> OrgScopeConfidence:
    """Assess single-org isolation from response rows without returning raw IDs (F15, F17)."""
    dict_rows = [r for r in rows if isinstance(r, dict)]
    if not dict_rows:
        return OrgScopeConfidence.UNKNOWN

    seen_ids: set[str] = set()
    seen_codes: set[str] = set()
    for r in dict_rows:
        if r.get("filial_id") is not None and str(r.get("filial_id")).strip():
            seen_ids.add(str(r["filial_id"]).strip())
        if r.get("filial_code") is not None and str(r.get("filial_code")).strip():
            seen_codes.add(str(r["filial_code"]).strip())

    if len(seen_ids) > 1 or len(seen_codes) > 1:
        return OrgScopeConfidence.MULTI_ORG_LEAK_DETECTED

    if seen_ids and expected_filial_id is not None:
        if seen_ids != {expected_filial_id.strip()}:
            return OrgScopeConfidence.ORG_MISMATCH
        return OrgScopeConfidence.CONFIRMED_SINGLE_ORG

    if seen_codes and expected_filial_code is not None:
        if seen_codes != {expected_filial_code.strip()}:
            return OrgScopeConfidence.ORG_MISMATCH
        return OrgScopeConfidence.CONFIRMED_SINGLE_ORG

    if seen_ids or seen_codes:
        return OrgScopeConfidence.CONSISTENT_SINGLE_ORG_UNCONFIRMED_ID

    return OrgScopeConfidence.HEADER_ONLY_UNVERIFIED


def _summarize_pagination(operation: OperationSpec, payload: dict[str, Any]) -> str:
    meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else payload.get("metadata")
    if isinstance(meta, dict):
        keys = sorted(str(k) for k in meta)
        if "next_cursor" in meta:
            has_more = str(meta.get("next_cursor")) != "-1"
            return f"cursor-headers(meta_keys={keys},has_more={has_more})"
        return f"metadata(keys={keys})"
    if "count" in payload:
        return f"{operation.pagination.mode}(count_present=true)"
    return operation.pagination.mode


def classify_read_response(
    operation: OperationSpec,
    *,
    http_status: int,
    raw_text: str,
    project_code_used: str,
    latency_ms: int | None = None,
    expected_filial_id: str | None = None,
    expected_filial_code: str | None = None,
    auth_transport_mode: str = "unknown",
) -> EndpointCheckResult:
    """Classify an HTTP response strictly with sanitized classifications and 10 dimensions."""
    result = _classify_read_response_inner(
        operation,
        http_status=http_status,
        raw_text=raw_text,
        project_code_used=project_code_used,
        latency_ms=latency_ms,
        expected_filial_id=expected_filial_id,
        expected_filial_code=expected_filial_code,
        auth_transport_mode=auth_transport_mode,
    )
    return _finalize_check_result(operation, result)


def _classify_read_response_inner(
    operation: OperationSpec,
    *,
    http_status: int,
    raw_text: str,
    project_code_used: str,
    latency_ms: int | None = None,
    expected_filial_id: str | None = None,
    expected_filial_code: str | None = None,
    auth_transport_mode: str = "unknown",
) -> EndpointCheckResult:
    if 300 <= http_status < 400:
        return EndpointCheckResult(
            operation_id=operation.id,
            path=operation.path,
            api_version=operation.api_version.value,
            project_code_used=project_code_used,
            outcome=VerificationOutcome.FAILED,
            http_status=http_status,
            latency_ms=latency_ms,
            row_count=None,
            has_limits_object=None,
            left_limit_quant=None,
            envelope_keys=[],
            notes="Redirect response blocked; credentials must never follow redirects",
            auth_outcome=AuthOutcome.UNKNOWN.value,
            error_classification=ErrorClassification.HTTP_REDIRECT.value,
            verification_confidence=VerificationConfidence.FAILED.value,
            auth_transport_mode=auth_transport_mode,
        )

    if http_status == 401:
        return EndpointCheckResult(
            operation_id=operation.id,
            path=operation.path,
            api_version=operation.api_version.value,
            project_code_used=project_code_used,
            outcome=VerificationOutcome.BLOCKED,
            http_status=http_status,
            latency_ms=latency_ms,
            row_count=None,
            has_limits_object=None,
            left_limit_quant=None,
            envelope_keys=[],
            notes="Authentication failed or credentials rejected (HTTP 401)",
            auth_outcome=AuthOutcome.UNAUTHENTICATED.value,
            error_classification=ErrorClassification.AUTH_UNAUTHENTICATED.value,
            verification_confidence=VerificationConfidence.BLOCKED.value,
            auth_transport_mode=auth_transport_mode,
        )

    if http_status == 403:
        return EndpointCheckResult(
            operation_id=operation.id,
            path=operation.path,
            api_version=operation.api_version.value,
            project_code_used=project_code_used,
            outcome=VerificationOutcome.BLOCKED,
            http_status=http_status,
            latency_ms=latency_ms,
            row_count=None,
            has_limits_object=None,
            left_limit_quant=None,
            envelope_keys=[],
            notes="External API access or endpoint permission denied (HTTP 403)",
            auth_outcome=AuthOutcome.FORBIDDEN.value,
            error_classification=ErrorClassification.AUTH_FORBIDDEN.value,
            verification_confidence=VerificationConfidence.BLOCKED.value,
            auth_transport_mode=auth_transport_mode,
        )

    if http_status == 429:
        has_limits_429: bool | None = None
        has_limit_flag_429: str | None = None
        left_limit_429: int | None = None
        try:
            parsed_429 = json.loads(raw_text)
        except ValueError:
            parsed_429 = None
        if isinstance(parsed_429, dict):
            has_limits_429 = isinstance(parsed_429.get("limits"), dict)
            has_limit_flag_429 = _extract_has_limit(parsed_429)
            left_limit_429 = _extract_left_limit(parsed_429)
        return EndpointCheckResult(
            operation_id=operation.id,
            path=operation.path,
            api_version=operation.api_version.value,
            project_code_used=project_code_used,
            outcome=VerificationOutcome.SKIPPED,
            http_status=http_status,
            latency_ms=latency_ms,
            row_count=None,
            has_limits_object=has_limits_429,
            limits_has_limit=has_limit_flag_429,
            left_limit_quant=left_limit_429,
            envelope_keys=[],
            notes="Rate limited (HTTP 429); paused to protect shared quota",
            auth_outcome=AuthOutcome.AUTHENTICATED.value,
            error_classification=ErrorClassification.RATE_LIMITED.value,
            verification_confidence=VerificationConfidence.SKIPPED.value,
            auth_transport_mode=auth_transport_mode,
        )

    if http_status != 200:
        err_cls = (
            ErrorClassification.HTTP_SERVER_ERROR
            if http_status >= 500
            else ErrorClassification.HTTP_CLIENT_ERROR
        )
        return EndpointCheckResult(
            operation_id=operation.id,
            path=operation.path,
            api_version=operation.api_version.value,
            project_code_used=project_code_used,
            outcome=VerificationOutcome.FAILED,
            http_status=http_status,
            latency_ms=latency_ms,
            row_count=None,
            has_limits_object=None,
            left_limit_quant=None,
            envelope_keys=[],
            notes=f"Unexpected HTTP {http_status} ({err_cls.value}); raw body omitted",
            auth_outcome=AuthOutcome.AUTHENTICATED.value,
            error_classification=err_cls.value,
            verification_confidence=VerificationConfidence.FAILED.value,
            auth_transport_mode=auth_transport_mode,
        )

    try:
        parsed = json.loads(raw_text)
    except ValueError:
        lowered = raw_text.lower()
        is_access_denial = "access" in lowered or "доступ" in lowered or "forbidden" in lowered
        outcome = (
            VerificationOutcome.BLOCKED if is_access_denial else VerificationOutcome.FAILED
        )
        err_cls = (
            ErrorClassification.ACCESS_DENIED_TEXT
            if is_access_denial
            else ErrorClassification.NON_JSON_RESPONSE
        )
        auth_out = (
            AuthOutcome.FORBIDDEN if is_access_denial else AuthOutcome.AUTHENTICATED
        )
        conf = (
            VerificationConfidence.BLOCKED
            if is_access_denial
            else VerificationConfidence.FAILED
        )
        return EndpointCheckResult(
            operation_id=operation.id,
            path=operation.path,
            api_version=operation.api_version.value,
            project_code_used=project_code_used,
            outcome=outcome,
            http_status=http_status,
            latency_ms=latency_ms,
            row_count=None,
            has_limits_object=None,
            left_limit_quant=None,
            envelope_keys=[],
            notes=(
                f"HTTP 200 non-JSON response classified as {err_cls.value} "
                f"(body_bytes={len(raw_text)})"
            ),
            auth_outcome=auth_out.value,
            error_classification=err_cls.value,
            verification_confidence=conf.value,
            auth_transport_mode=auth_transport_mode,
        )

    if not isinstance(parsed, dict):
        return EndpointCheckResult(
            operation_id=operation.id,
            path=operation.path,
            api_version=operation.api_version.value,
            project_code_used=project_code_used,
            outcome=VerificationOutcome.FAILED,
            http_status=http_status,
            latency_ms=latency_ms,
            row_count=None,
            has_limits_object=None,
            left_limit_quant=None,
            envelope_keys=[],
            notes=f"Expected JSON object, got {type(parsed).__name__}",
            auth_outcome=AuthOutcome.AUTHENTICATED.value,
            error_classification=ErrorClassification.INVALID_JSON_TYPE.value,
            verification_confidence=VerificationConfidence.FAILED.value,
            auth_transport_mode=auth_transport_mode,
        )

    envelope_keys = sorted(str(k) for k in parsed)
    has_limits = isinstance(parsed.get("limits"), dict)
    has_limit_flag = _extract_has_limit(parsed)
    left_limit = _extract_left_limit(parsed)

    if any(k in parsed for k in ("error_code", "error", "errors")):
        err_code = parsed.get("error_code")
        safe_code = err_code if isinstance(err_code, int) else "present"
        return EndpointCheckResult(
            operation_id=operation.id,
            path=operation.path,
            api_version=operation.api_version.value,
            project_code_used=project_code_used,
            outcome=VerificationOutcome.FAILED,
            http_status=http_status,
            latency_ms=latency_ms,
            row_count=None,
            has_limits_object=has_limits,
            limits_has_limit=has_limit_flag,
            left_limit_quant=left_limit,
            envelope_keys=envelope_keys,
            notes=f"HTTP 200 application error envelope (error_code={safe_code}); raw text omitted",
            auth_outcome=AuthOutcome.AUTHENTICATED.value,
            error_classification=ErrorClassification.APP_ERROR_JSON.value,
            envelope_valid=False,
            verification_confidence=VerificationConfidence.FAILED.value,
            auth_transport_mode=auth_transport_mode,
        )

    primary_key = operation.response_schema.primary_collection_key
    if primary_key is None:
        if not operation.response_schema.fields:
            return EndpointCheckResult(
                operation_id=operation.id,
                path=operation.path,
                api_version=operation.api_version.value,
                project_code_used=project_code_used,
                outcome=VerificationOutcome.INCONCLUSIVE,
                http_status=http_status,
                latency_ms=latency_ms,
                row_count=None,
                has_limits_object=has_limits,
            limits_has_limit=has_limit_flag,
                left_limit_quant=left_limit,
                envelope_keys=envelope_keys,
                notes="Catalog lacks primary_collection_key for contract verification",
                auth_outcome=AuthOutcome.AUTHENTICATED.value,
                envelope_valid=False,
                verification_confidence=VerificationConfidence.INCONCLUSIVE_MISSING_CONTRACT.value,
                auth_transport_mode=auth_transport_mode,
            )
        contract_report = validate_response_contract(operation, parsed)
        pagination_observed = _summarize_pagination(operation, parsed)
        if not contract_report.envelope_valid or contract_report.field_contract_valid is False:
            return EndpointCheckResult(
                operation_id=operation.id,
                path=operation.path,
                api_version=operation.api_version.value,
                project_code_used=project_code_used,
                outcome=VerificationOutcome.FAILED,
                http_status=http_status,
                latency_ms=latency_ms,
                row_count=1,
                has_limits_object=has_limits,
            limits_has_limit=has_limit_flag,
                left_limit_quant=left_limit,
                envelope_keys=envelope_keys,
                notes="Scalar response envelope failed hierarchical field contract validation",
                auth_outcome=AuthOutcome.AUTHENTICATED.value,
                error_classification=ErrorClassification.FIELD_SCHEMA_MISMATCH.value,
                envelope_valid=contract_report.envelope_valid,
                field_contract_available=True,
                field_contract_valid=False,
                field_validation_errors=contract_report.errors[:20],
                pagination_observed=pagination_observed,
                verification_confidence=VerificationConfidence.FAILED.value,
                auth_transport_mode=auth_transport_mode,
            )
        return EndpointCheckResult(
            operation_id=operation.id,
            path=operation.path,
            api_version=operation.api_version.value,
            project_code_used=project_code_used,
            outcome=VerificationOutcome.PASSED,
            http_status=http_status,
            latency_ms=latency_ms,
            row_count=1,
            has_limits_object=has_limits,
            limits_has_limit=has_limit_flag,
            left_limit_quant=left_limit,
            envelope_keys=envelope_keys,
            notes="Authenticated scalar response envelope and field contract verified",
            auth_outcome=AuthOutcome.AUTHENTICATED.value,
            error_classification=ErrorClassification.NONE.value,
            envelope_valid=True,
            field_contract_available=True,
            field_contract_valid=True,
            org_scope_confidence=OrgScopeConfidence.HEADER_ONLY_UNVERIFIED.value,
            pagination_observed=pagination_observed,
            verification_confidence=VerificationConfidence.FULL_CONTRACT.value,
            auth_transport_mode=auth_transport_mode,
        )

    if primary_key not in parsed:
        return EndpointCheckResult(
            operation_id=operation.id,
            path=operation.path,
            api_version=operation.api_version.value,
            project_code_used=project_code_used,
            outcome=VerificationOutcome.FAILED,
            http_status=http_status,
            latency_ms=latency_ms,
            row_count=None,
            has_limits_object=has_limits,
            limits_has_limit=has_limit_flag,
            left_limit_quant=left_limit,
            envelope_keys=envelope_keys,
            notes=f"Expected envelope key '{primary_key}' missing",
            auth_outcome=AuthOutcome.AUTHENTICATED.value,
            error_classification=ErrorClassification.MISSING_ENVELOPE_KEY.value,
            envelope_valid=False,
            verification_confidence=VerificationConfidence.FAILED.value,
            auth_transport_mode=auth_transport_mode,
        )

    collection = parsed[primary_key]
    if not isinstance(collection, list):
        return EndpointCheckResult(
            operation_id=operation.id,
            path=operation.path,
            api_version=operation.api_version.value,
            project_code_used=project_code_used,
            outcome=VerificationOutcome.FAILED,
            http_status=http_status,
            latency_ms=latency_ms,
            row_count=None,
            has_limits_object=has_limits,
            limits_has_limit=has_limit_flag,
            left_limit_quant=left_limit,
            envelope_keys=envelope_keys,
            notes=f"Expected list under '{primary_key}', got {type(collection).__name__}",
            auth_outcome=AuthOutcome.AUTHENTICATED.value,
            error_classification=ErrorClassification.INVALID_COLLECTION_TYPE.value,
            envelope_valid=False,
            verification_confidence=VerificationConfidence.FAILED.value,
            auth_transport_mode=auth_transport_mode,
        )

    contract_report = validate_response_contract(operation, parsed)
    pagination_observed = _summarize_pagination(operation, parsed)
    row_count = len(collection)

    if row_count == 0:
        if not contract_report.envelope_valid:
            return EndpointCheckResult(
                operation_id=operation.id,
                path=operation.path,
                api_version=operation.api_version.value,
                project_code_used=project_code_used,
                outcome=VerificationOutcome.FAILED,
                http_status=http_status,
                latency_ms=latency_ms,
                row_count=0,
                has_limits_object=has_limits,
            limits_has_limit=has_limit_flag,
                left_limit_quant=left_limit,
                envelope_keys=envelope_keys,
                notes="Envelope contract validation failed on 0-row payload",
                auth_outcome=AuthOutcome.AUTHENTICATED.value,
                error_classification=ErrorClassification.FIELD_SCHEMA_MISMATCH.value,
                envelope_valid=False,
                field_contract_available=contract_report.field_contract_available,
                field_contract_valid=None,
                field_validation_errors=contract_report.errors[:20],
                pagination_observed=pagination_observed,
                verification_confidence=VerificationConfidence.FAILED.value,
                auth_transport_mode=auth_transport_mode,
            )
        return EndpointCheckResult(
            operation_id=operation.id,
            path=operation.path,
            api_version=operation.api_version.value,
            project_code_used=project_code_used,
            outcome=VerificationOutcome.INCONCLUSIVE,
            http_status=http_status,
            latency_ms=latency_ms,
            row_count=0,
            has_limits_object=has_limits,
            limits_has_limit=has_limit_flag,
            left_limit_quant=left_limit,
            envelope_keys=envelope_keys,
            notes=(
                "Auth succeeded and envelope matched, but 0 rows returned; "
                "row schema unconfirmed"
            ),
            auth_outcome=AuthOutcome.AUTHENTICATED.value,
            error_classification=ErrorClassification.NONE.value,
            envelope_valid=True,
            field_contract_available=contract_report.field_contract_available,
            field_contract_valid=None,
            org_scope_confidence=OrgScopeConfidence.UNKNOWN.value,
            pagination_observed=pagination_observed,
            verification_confidence=VerificationConfidence.INCONCLUSIVE_EMPTY_ROWS.value,
            auth_transport_mode=auth_transport_mode,
        )

    org_scope = _assess_org_scope(
        collection,
        expected_filial_id=expected_filial_id,
        expected_filial_code=expected_filial_code,
    )
    if org_scope in (
        OrgScopeConfidence.MULTI_ORG_LEAK_DETECTED,
        OrgScopeConfidence.ORG_MISMATCH,
    ):
        return EndpointCheckResult(
            operation_id=operation.id,
            path=operation.path,
            api_version=operation.api_version.value,
            project_code_used=project_code_used,
            outcome=VerificationOutcome.FAILED,
            http_status=http_status,
            latency_ms=latency_ms,
            row_count=row_count,
            has_limits_object=has_limits,
            limits_has_limit=has_limit_flag,
            left_limit_quant=left_limit,
            envelope_keys=envelope_keys,
            notes=f"Organizational scope check failed ({org_scope.value})",
            auth_outcome=AuthOutcome.AUTHENTICATED.value,
            error_classification=ErrorClassification.ORG_SCOPE_MISMATCH.value,
            envelope_valid=contract_report.envelope_valid,
            field_contract_available=contract_report.field_contract_available,
            field_contract_valid=contract_report.field_contract_valid,
            field_validation_errors=contract_report.errors[:20],
            org_scope_confidence=org_scope.value,
            pagination_observed=pagination_observed,
            verification_confidence=VerificationConfidence.FAILED.value,
            auth_transport_mode=auth_transport_mode,
        )

    if not contract_report.envelope_valid or contract_report.field_contract_valid is False:
        return EndpointCheckResult(
            operation_id=operation.id,
            path=operation.path,
            api_version=operation.api_version.value,
            project_code_used=project_code_used,
            outcome=VerificationOutcome.FAILED,
            http_status=http_status,
            latency_ms=latency_ms,
            row_count=row_count,
            has_limits_object=has_limits,
            limits_has_limit=has_limit_flag,
            left_limit_quant=left_limit,
            envelope_keys=envelope_keys,
            notes="Response envelope or field-level row contract validation failed",
            auth_outcome=AuthOutcome.AUTHENTICATED.value,
            error_classification=ErrorClassification.FIELD_SCHEMA_MISMATCH.value,
            envelope_valid=contract_report.envelope_valid,
            field_contract_available=contract_report.field_contract_available,
            field_contract_valid=contract_report.field_contract_valid,
            field_validation_errors=contract_report.errors[:20],
            org_scope_confidence=org_scope.value,
            pagination_observed=pagination_observed,
            verification_confidence=VerificationConfidence.FAILED.value,
            auth_transport_mode=auth_transport_mode,
        )

    if not contract_report.field_contract_available:
        return EndpointCheckResult(
            operation_id=operation.id,
            path=operation.path,
            api_version=operation.api_version.value,
            project_code_used=project_code_used,
            outcome=VerificationOutcome.INCONCLUSIVE,
            http_status=http_status,
            latency_ms=latency_ms,
            row_count=row_count,
            has_limits_object=has_limits,
            limits_has_limit=has_limit_flag,
            left_limit_quant=left_limit,
            envelope_keys=envelope_keys,
            notes=(
                "Envelope matched with non-empty rows, "
                "but catalog lacks hierarchical row contract"
            ),
            auth_outcome=AuthOutcome.AUTHENTICATED.value,
            error_classification=ErrorClassification.NONE.value,
            envelope_valid=True,
            field_contract_available=False,
            field_contract_valid=None,
            org_scope_confidence=org_scope.value,
            pagination_observed=pagination_observed,
            verification_confidence=VerificationConfidence.ENVELOPE_ONLY.value,
            auth_transport_mode=auth_transport_mode,
        )

    return EndpointCheckResult(
        operation_id=operation.id,
        path=operation.path,
        api_version=operation.api_version.value,
        project_code_used=project_code_used,
        outcome=VerificationOutcome.PASSED,
        http_status=http_status,
        latency_ms=latency_ms,
        row_count=row_count,
        has_limits_object=has_limits,
        limits_has_limit=has_limit_flag,
        left_limit_quant=left_limit,
        envelope_keys=envelope_keys,
        notes="Authenticated response, envelope, and hierarchical row contract verified",
        auth_outcome=AuthOutcome.AUTHENTICATED.value,
        error_classification=ErrorClassification.NONE.value,
        envelope_valid=True,
        field_contract_available=True,
        field_contract_valid=True,
        org_scope_confidence=org_scope.value,
        pagination_observed=pagination_observed,
        verification_confidence=VerificationConfidence.FULL_CONTRACT.value,
        auth_transport_mode=auth_transport_mode,
    )


def assert_read_only_eligible(operation: OperationSpec) -> None:
    """Reject any write, destructive, unknown, or unofficial operation before transport."""
    if not operation.official_verified:
        raise SecurityError(f"Operation '{operation.id}' is not officially documented")
    if operation.risk != OperationRisk.READ:
        raise SecurityError(
            f"Read-only verifier refuses non-read operation '{operation.id}' "
            f"(risk={operation.risk.value})"
        )


def _should_halt_run(
    op: OperationSpec,
    res: EndpointCheckResult,
    *,
    min_remaining_quota: int,
    require_known_quota: bool,
) -> str | None:
    if res.error_classification == ErrorClassification.HTTP_REDIRECT.value:
        return "redirect_blocked"
    if (
        res.http_status == 401
        or res.error_classification == ErrorClassification.AUTH_UNAUTHENTICATED.value
    ):
        return "authentication_failed"
    if res.http_status == 403 or res.error_classification in (
        ErrorClassification.AUTH_FORBIDDEN.value,
        ErrorClassification.ACCESS_DENIED_TEXT.value,
    ):
        return "permission_denied"
    if res.error_classification == ErrorClassification.ORG_SCOPE_MISMATCH.value:
        return "unexpected_org_scope"
    if res.http_status == 429 or res.error_classification == ErrorClassification.RATE_LIMITED.value:
        return "rate_limited"
    if res.left_limit_quant is not None and res.left_limit_quant <= min_remaining_quota:
        return "quota_floor_reached"
    if (
        require_known_quota
        and op.response_schema.has_limits_object is True
        and res.http_status == 200
        and res.outcome in (VerificationOutcome.PASSED, VerificationOutcome.INCONCLUSIVE)
        and res.limits_has_limit != "N"
        and res.left_limit_quant is None
    ):
        return "unknown_quota_state"
    if (res.http_status is not None and res.http_status >= 500) or (
        res.error_classification == ErrorClassification.TRANSPORT_ERROR.value
    ):
        return "upstream_or_transport_error"
    return None


def run_read_verification(
    catalog: CatalogDocument,
    config: SmartUpRuntimeConfig,
    *,
    operation_ids: list[str] | None = None,
    project_code_strategy: str = "doc_example",
    max_requests: int = 10,
    min_remaining_quota: int = 20,
    require_known_quota: bool = True,
    probe_inputs: Mapping[str, Mapping[str, Any]] | None = None,
    timeout_seconds: float = 20.0,
    transport: httpx.BaseTransport | None = None,
    incident_state_path: Path | None = None,
    live_authorization: LiveVerificationAuthorization | None = None,
    live_auth_boundary: LiveAuthorizationBoundary | None = None,
    shared_incident_store: SharedIncidentStateStore | None = None,
    now: datetime | None = None,
) -> list[EndpointCheckResult]:
    """Execute bounded read-only checks over selected read endpoints with safety halts."""
    config.assert_live_verification_allowed()
    validate_api_url(config.base_url)

    def _assert_all_incident_guards() -> None:
        assert_no_org_scope_suspension(incident_state_path)
        if (
            transport is None
            or os.environ.get("SMARTUP_INCIDENT_STATE_PATH", "").strip()
        ):
            assert_no_org_scope_suspension(None)
        if shared_incident_store is not None:
            shared_incident_store.assert_not_suspended()

    _assert_all_incident_guards()

    if transport is None or live_authorization is not None or live_auth_boundary is not None:
        if live_authorization is None or live_auth_boundary is None:
            raise OrgScopeSuspensionError(
                "Live SmartUp verification is unavailable by default in v0.3.0-alpha without "
                "a trusted LiveAuthorizationBoundary and signed LiveVerificationAuthorization (F32)"
            )
        try:
            live_auth_boundary.verify_authorization(
                live_authorization,
                environment=config.environment,
                api_origin=config.base_url,
                filial_id=config.filial_id,
                now=now,
            )
        except SecurityError as exc:
            raise OrgScopeSuspensionError(
                f"Live verification authorization rejected: {exc}"
            ) from exc

    auth_transport_mode = (
        "mock_transport"
        if transport is not None
        else ("live_proxy" if config.auth_mode == AuthMode.PROXY else "live_basic")
    )

    by_id = {op.id: op for op in catalog.operations}
    if operation_ids is not None:
        selected = [by_id[op_id] for op_id in operation_ids]
    else:
        selected = [
            op
            for op in catalog.operations
            if op.official_verified and op.risk == OperationRisk.READ
        ]

    for op in selected:
        assert_read_only_eligible(op)

    results: list[EndpointCheckResult] = []
    requests_sent = 0
    halt_reason: str | None = None

    with httpx.Client(
        base_url=config.base_url,
        verify=True,
        follow_redirects=False,
        timeout=timeout_seconds,
        transport=transport,
    ) as client:
        for op in selected:
            proj = resolve_project_code(op, strategy=project_code_strategy)
            if halt_reason is None and requests_sent < max_requests:
                try:
                    _assert_all_incident_guards()
                except OrgScopeSuspensionError:
                    halt_reason = "org_scope_suspension_active"

            if halt_reason is not None or requests_sent >= max_requests:
                reason = halt_reason or "request_budget_reached"
                results.append(
                    _finalize_check_result(
                        op,
                        EndpointCheckResult(
                            operation_id=op.id,
                            path=op.path,
                            api_version=op.api_version.value,
                            project_code_used=proj,
                            outcome=VerificationOutcome.SKIPPED,
                            http_status=None,
                            latency_ms=None,
                            row_count=None,
                            has_limits_object=None,
                            left_limit_quant=None,
                            envelope_keys=[],
                            notes=f"Skipped due to safety halt ({reason})",
                            auth_outcome=AuthOutcome.NOT_EXECUTED.value,
                            error_classification=ErrorClassification.SKIPPED_BY_HALT.value,
                            verification_confidence=VerificationConfidence.SKIPPED.value,
                            auth_transport_mode=auth_transport_mode,
                        ),
                    )
                )
                continue

            op_inputs = (probe_inputs or {}).get(op.id)
            try:
                body, extra_hdrs = build_bounded_read_payload(
                    op,
                    timezone_name=config.timezone_name,
                    filial_id=config.filial_id,
                    filial_code=config.filial_code,
                    probe_inputs=op_inputs,
                )
            except ProbeBlockedError:
                results.append(
                    _finalize_check_result(
                        op,
                        EndpointCheckResult(
                            operation_id=op.id,
                            path=op.path,
                            api_version=op.api_version.value,
                            project_code_used=proj,
                            outcome=VerificationOutcome.BLOCKED,
                            http_status=None,
                            latency_ms=None,
                            row_count=None,
                            has_limits_object=None,
                            left_limit_quant=None,
                            envelope_keys=[],
                            notes=(
                                "Blocked before transport: "
                                "safe bounded request parameters unavailable"
                            ),
                            auth_outcome=AuthOutcome.NOT_EXECUTED.value,
                            error_classification=ErrorClassification.PROBE_BLOCKED.value,
                            verification_confidence=VerificationConfidence.BLOCKED.value,
                            auth_transport_mode=auth_transport_mode,
                        ),
                    )
                )
                continue

            headers = config.build_headers(project_code=proj, extra_headers=extra_hdrs)
            started = time.monotonic()
            try:
                response = client.request(op.http_method, op.path, headers=headers, json=body)
                elapsed_ms = int((time.monotonic() - started) * 1000)
                requests_sent += 1
            except httpx.HTTPError as exc:
                elapsed_ms = int((time.monotonic() - started) * 1000)
                requests_sent += 1
                res = _finalize_check_result(
                    op,
                    EndpointCheckResult(
                        operation_id=op.id,
                        path=op.path,
                        api_version=op.api_version.value,
                        project_code_used=proj,
                        outcome=VerificationOutcome.FAILED,
                        http_status=None,
                        latency_ms=elapsed_ms,
                        row_count=None,
                        has_limits_object=None,
                        left_limit_quant=None,
                        envelope_keys=[],
                        notes=f"Transport failure ({type(exc).__name__}); details omitted",
                        auth_outcome=AuthOutcome.UNKNOWN.value,
                        error_classification=ErrorClassification.TRANSPORT_ERROR.value,
                        verification_confidence=VerificationConfidence.FAILED.value,
                        auth_transport_mode=auth_transport_mode,
                    ),
                )
                results.append(res)
                halt_reason = "upstream_or_transport_error"
                continue

            res = classify_read_response(
                op,
                http_status=response.status_code,
                raw_text=response.text,
                project_code_used=proj,
                latency_ms=elapsed_ms,
                expected_filial_id=config.filial_id,
                expected_filial_code=config.filial_code,
                auth_transport_mode=auth_transport_mode,
            )
            results.append(res)

            if res.error_classification == ErrorClassification.ORG_SCOPE_MISMATCH.value:
                record_org_scope_incident(
                    operation_id=op.id,
                    path=op.path,
                    classification=res.org_scope_confidence,
                    auth_transport_mode=auth_transport_mode,
                    notes=res.notes,
                    incident_state_path=incident_state_path,
                    shared_incident_store=shared_incident_store,
                )

            halt_reason = _should_halt_run(
                op,
                res,
                min_remaining_quota=min_remaining_quota,
                require_known_quota=require_known_quota,
            )

    return results
