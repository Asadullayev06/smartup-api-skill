"""Shared 18-stage request/response pipeline for synchronous and asynchronous SDK clients."""

from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from smartup.models import OperationRisk, OperationSpec
from smartup.read_verifier import OrgScopeConfidence, resolve_project_code
from smartup.sdk.config import OrganizationContext, SmartUpConfig
from smartup.sdk.contracts_typed import (
    ContractValidationMode,
    ParsedContractResult,
    validate_and_parse_request,
    validate_and_parse_response,
)
from smartup.sdk.errors import (
    ApplicationError,
    AuthenticationError,
    IncompleteExportError,
    PaginationError,
    PermissionDeniedError,
    QuotaExceededError,
    RequestValidationError,
    SmartUpError,
    TransportError,
    UnknownQuotaStateError,
)
from smartup.sdk.normalization import normalize_row
from smartup.sdk.observability import MockEvidenceRecorder, VerificationMetadata
from smartup.sdk.pagination import (
    ContinuationState,
    PaginationCompleteness,
    PaginationResult,
    PaginationTracker,
    compute_request_filter_hash,
)
from smartup.sdk.policy import (
    ExecutionPolicyEngine,
    OrgScopeCheckOutcome,
    aggregate_org_scope_outcomes,
)
from smartup.sdk.quota import QuotaManager, QuotaState, QuotaStatus
from smartup.sdk.registry import OperationRegistry
from smartup.sdk.transport import TransportResponse
from smartup.security import DEFAULT_BASE_URL, PreparedWriteApproval, canonical_payload_hash

_PROTECTED_EXTRA_HEADERS = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "filial_id",
        "project_code",
        "host",
        "content-length",
    }
)


@dataclass(frozen=True)
class ReadRequest:
    """Explicit bounded read request specification."""

    operation_id: str
    payload: dict[str, Any]
    max_pages: int = 10
    max_rows: int | None = None
    page_size: int | None = None
    start_cursor: str = "0"
    start_offset: int | None = None
    start_page_number: int | None = None
    continuation: ContinuationState | None = None
    sync_generation: int = 1
    scope_digest: str = ""
    dedup_memory_cap: int = 20_000
    extra_headers: dict[str, str] = field(default_factory=dict)
    validation_mode: ContractValidationMode = ContractValidationMode.PERMISSIVE_OBSERVATION
    project_code_strategy: str = "doc_example"
    require_complete: bool = False


@dataclass(frozen=True)
class ReadResult:
    """Structured result from executing a bounded read across one or more pages."""

    operation_id: str
    rows: tuple[dict[str, Any], ...]
    raw_rows: tuple[dict[str, Any], ...]
    unexpected_fields: tuple[dict[str, Any], ...]
    pages_envelopes: tuple[dict[str, Any], ...]
    pagination: PaginationResult
    quota: QuotaState
    org_scope: OrgScopeCheckOutcome
    verification: VerificationMetadata
    completed: bool
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class StreamPage:
    """Single streamed page carrying normalized rows, raw rows, and live progress metadata."""

    page_index: int
    rows: tuple[dict[str, Any], ...]
    raw_rows: tuple[dict[str, Any], ...]
    pagination: PaginationResult
    quota: QuotaState
    org_scope: OrgScopeCheckOutcome


@dataclass(frozen=True)
class WritePreparation:
    """Local validation, hash binding, and read-back plan for a write/destructive operation."""

    operation_id: str
    risk: str
    method: str
    path: str
    api_origin: str
    project_code: str
    organization: OrganizationContext
    payload_hash: str
    contract_hash: str
    request_schema_hash: str
    validation_valid: bool
    validation_errors: tuple[str, ...]
    prepared_approval: PreparedWriteApproval
    readback_requirements: tuple[str, ...]
    verification_limitations: str
    local_preview: dict[str, Any]
    write_execution_disabled: bool = True
    live_activation_enabled: bool = False


@dataclass
class _PreparedReadContext:
    operation: OperationSpec
    project_code: str
    base_headers: dict[str, str]
    tracker: PaginationTracker
    mode: ContractValidationMode
    require_complete: bool
    retain_history: bool = True
    started_monotonic: float = field(default_factory=time.monotonic)
    normalized_rows: list[dict[str, Any]] = field(default_factory=list)
    raw_rows: list[dict[str, Any]] = field(default_factory=list)
    unexpected_rows: list[dict[str, Any]] = field(default_factory=list)
    envelopes: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stream_row_count: int = 0
    retries_total: int = 0
    requests_sent: int = 0
    last_quota: QuotaState = field(default_factory=lambda: QuotaState(status=QuotaStatus.UNKNOWN))
    last_org_outcome: OrgScopeCheckOutcome | None = None
    last_parsed: ParsedContractResult | None = None
    has_unknown_presence_fields: bool = False
    unknown_presence_field_count: int = 0
    error_classification: str = "none"


def prepare_read_stage(
    request: ReadRequest,
    *,
    registry: OperationRegistry,
    config: SmartUpConfig,
    policy: ExecutionPolicyEngine,
    has_mock_transport: bool,
    retain_history: bool = True,
) -> _PreparedReadContext:
    """Stages 1–7: Resolve op, risk, policy, org context, headers, schema, and pagination bounds."""
    op = registry.get(request.operation_id)
    policy.assert_read_execution_allowed(op, has_mock_transport=has_mock_transport)

    if request.payload is None or not isinstance(request.payload, dict):
        raise RequestValidationError(
            "Read payload must be a JSON object dict; None/non-dict payloads are rejected",
            operation_id=op.id,
        )
    if op.pagination.mode == "default-30-day-window" and len(request.payload) == 0:
        raise RequestValidationError(
            f"Empty {{}} request rejected for '{op.id}': pass explicit bounded filters",
            operation_id=op.id,
        )

    project_code = resolve_project_code(op, strategy=request.project_code_strategy)
    provider = config.credential_provider
    assert provider is not None
    auth_header = provider.get_authorization_header(config.base_url)

    base_headers: dict[str, str] = {
        "Authorization": auth_header,
        "Content-Type": "application/json",
        "Accept": "application/json",
        "project_code": project_code,
        "filial_id": config.organization.filial_id,
    }
    for k, v in request.extra_headers.items():
        if k.strip().lower() in _PROTECTED_EXTRA_HEADERS:
            raise RequestValidationError(
                f"Overriding protected header '{k}' via extra_headers is forbidden",
                operation_id=op.id,
            )
        base_headers[k] = v

    validate_and_parse_request(op, request.payload, mode=request.validation_mode)

    resolved_start_cursor = str(request.extra_headers.get("cursor") or request.start_cursor)
    resolved_page_size = request.page_size
    if resolved_page_size is None and "limit" in request.extra_headers:
        try:
            resolved_page_size = int(request.extra_headers["limit"])
        except ValueError as exc:
            raise RequestValidationError(
                "Invalid integer limit in extra_headers",
                operation_id=op.id,
            ) from exc

    _, _, op_hash = registry.contract_hashes(op.id)
    filter_hash = compute_request_filter_hash(request.payload)

    tracker = PaginationTracker(
        operation=op,
        base_payload=dict(request.payload),
        max_pages=request.max_pages,
        max_rows=request.max_rows,
        page_size=resolved_page_size,
        start_cursor=resolved_start_cursor,
        start_offset=request.start_offset,
        start_page_number=request.start_page_number,
        filter_hash=filter_hash,
        contract_hash=op_hash,
        scope_digest=request.scope_digest,
        sync_generation=request.sync_generation,
        continuation=request.continuation,
        dedup_memory_cap=request.dedup_memory_cap,
    )
    return _PreparedReadContext(
        operation=op,
        project_code=project_code,
        base_headers=base_headers,
        tracker=tracker,
        mode=request.validation_mode,
        require_complete=request.require_complete,
        retain_history=retain_history,
    )


def _detect_app_error(payload: Mapping[str, Any], *, operation_id: str) -> None:
    err = payload.get("error")
    err_code = payload.get("error_code")
    errs = payload.get("errors")
    if (
        (err not in (None, "", False))
        or (err_code not in (None, "", 0, "0"))
        or (isinstance(errs, list) and len(errs) > 0)
    ):
        safe_code = (
            err_code if isinstance(err_code, (int, str)) and str(err_code).isdigit() else None
        )
        raise ApplicationError(
            f"SmartUp HTTP 200 application error for '{operation_id}' (raw message redacted)",
            operation_id=operation_id,
            http_status=200,
            details={"error_code": safe_code, "has_errors_list": isinstance(errs, list)},
        )


def process_read_page_stage(
    ctx: _PreparedReadContext,
    *,
    response: TransportResponse,
    retries_used: int,
    request_body: Mapping[str, Any],
    config: SmartUpConfig,
    policy: ExecutionPolicyEngine,
    quota_manager: QuotaManager,
) -> tuple[bool, tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    """Stages 11–17: classify errors, validate envelope/rows, scope, normalize, paginate."""
    op = ctx.operation
    ctx.requests_sent += 1 + retries_used
    ctx.retries_total += retries_used

    if response.status_code == 401:
        raise AuthenticationError(
            f"SmartUp authentication rejected (HTTP 401) on '{op.id}'",
            operation_id=op.id,
            http_status=401,
        )
    if response.status_code == 403:
        raise PermissionDeniedError(
            f"SmartUp account lacks external API permission (HTTP 403) on '{op.id}'",
            operation_id=op.id,
            http_status=403,
        )
    if response.status_code == 429:
        body_429: Mapping[str, Any] | None = None
        try:
            maybe = response.json_object(operation_id=op.id)
            if isinstance(maybe, Mapping):
                body_429 = maybe
        except SmartUpError:
            body_429 = None
        quota_manager.observe_response(
            op.id,
            payload=body_429,
            http_status=429,
            headers=response.headers,
            expects_limits_object=bool(op.response_schema.has_limits_object),
        )
        raise QuotaExceededError("HTTP 429 rate limited", operation_id=op.id, http_status=429)

    if response.status_code >= 400:
        raise TransportError(
            f"Upstream returned HTTP {response.status_code} for '{op.id}'",
            operation_id=op.id,
            http_status=response.status_code,
            error_classification=(
                "http_server_error" if response.status_code >= 500 else "http_client_error"
            ),
            retryable=response.status_code >= 500,
        )

    raw_json = response.json_object(operation_id=op.id)
    if not isinstance(raw_json, dict):
        raise ApplicationError(
            f"Expected JSON object envelope for '{op.id}', got {type(raw_json).__name__}",
            operation_id=op.id,
            http_status=response.status_code,
            error_classification="invalid_json_type",
        )

    _detect_app_error(raw_json, operation_id=op.id)

    parsed = validate_and_parse_response(op, raw_json, mode=ctx.mode)
    ctx.last_parsed = parsed
    if parsed.unknown_presence_fields:
        ctx.has_unknown_presence_fields = True
        ctx.unknown_presence_field_count = len(parsed.unknown_presence_fields)

    accepted_raw, truncated_by_budget = ctx.tracker.clip_rows_to_budget(list(parsed.raw_rows))
    take_n = len(accepted_raw)
    accepted_validated = parsed.validated_rows[:take_n]
    accepted_unexpected = parsed.unexpected_row_fields[:take_n]

    page_org_outcome = policy.evaluate_response_org_scope(
        op,
        accepted_raw,
        record_incident_on_mismatch=False,
    )
    if ctx.last_org_outcome is None:
        ctx.last_org_outcome = page_org_outcome
    else:
        ctx.last_org_outcome = aggregate_org_scope_outcomes(
            op, [ctx.last_org_outcome, page_org_outcome]
        )

    page_norm_rows: list[dict[str, Any]] = []
    for raw_r in accepted_validated:
        norm = normalize_row(op, raw_r, timezone_name=config.timezone_name)
        page_norm_rows.append(norm)
        if ctx.retain_history:
            ctx.normalized_rows.append(norm)

    ctx.stream_row_count += len(page_norm_rows)
    if ctx.retain_history:
        ctx.raw_rows.extend(accepted_raw)
        ctx.unexpected_rows.extend(accepted_unexpected)
        ctx.envelopes.append(parsed.validated_envelope)

    should_continue = ctx.tracker.observe_page(
        envelope=raw_json,
        rows=accepted_raw,
        request_body=request_body,
        truncated_by_row_budget=truncated_by_budget,
    )

    try:
        q_state = quota_manager.observe_response(
            op.id,
            payload=raw_json,
            http_status=response.status_code,
            headers=response.headers,
            expects_limits_object=bool(op.response_schema.has_limits_object),
        )
        ctx.last_quota = q_state
        if q_state.status == QuotaStatus.KNOWN_EXHAUSTED:
            ctx.tracker.mark_halted(
                completeness=PaginationCompleteness.INCOMPLETE_QUOTA,
                reason="quota_floor_reached",
            )
            should_continue = False
        elif q_state.has_limit == "Y" and q_state.status == QuotaStatus.UNKNOWN:
            ctx.tracker.mark_halted(
                completeness=PaginationCompleteness.INCOMPLETE_QUOTA,
                reason="unknown_quota_state",
            )
            should_continue = False
    except UnknownQuotaStateError:
        ctx.tracker.mark_halted(
            completeness=PaginationCompleteness.INCOMPLETE_QUOTA,
            reason="unknown_quota_state",
        )
        raise

    return should_continue, tuple(page_norm_rows), tuple(accepted_raw)


def finalize_stream_telemetry(
    ctx: _PreparedReadContext,
    *,
    registry: OperationRegistry,
    config: SmartUpConfig,
    recorder: MockEvidenceRecorder,
    enforce_completion: bool = True,
) -> tuple[PaginationResult, VerificationMetadata, OrgScopeCheckOutcome, tuple[str, ...]]:
    """Stage 18 shared helper: cleanup tracker, enforce completeness, and build telemetry."""
    try:
        pag = ctx.tracker.build_result()
    finally:
        ctx.tracker.close()

    if enforce_completion:
        if ctx.require_complete and not pag.completed:
            raise IncompleteExportError(
                f"Export for '{ctx.operation.id}' finished incomplete ({pag.incomplete_reason})",
                operation_id=ctx.operation.id,
                details={
                    "completeness": pag.completeness.value,
                    "reason": pag.incomplete_reason,
                },
            )
        if pag.completeness in (
            PaginationCompleteness.INCOMPLETE_CURSOR_CYCLE,
            PaginationCompleteness.INCOMPLETE_DUPLICATE_PAGE,
        ):
            raise PaginationError(
                f"Pagination integrity failure for '{ctx.operation.id}': {pag.incomplete_reason}",
                operation_id=ctx.operation.id,
                details={"completeness": pag.completeness.value},
            )

    req_h, resp_h, op_h = registry.contract_hashes(ctx.operation.id)
    org_out = ctx.last_org_outcome or OrgScopeCheckOutcome(
        model=registry.org_scope_model(ctx.operation.id),
        confidence=OrgScopeConfidence.UNKNOWN,
        observed_filial_ids=(),
        observed_filial_codes=(),
        row_count=0,
    )
    elapsed = round((time.monotonic() - ctx.started_monotonic) * 1000.0, 3)

    meta = VerificationMetadata(
        operation_id=ctx.operation.id,
        api_generation=ctx.operation.api_version.value,
        contract_revision=registry.catalog.official_docs_release or "unknown",
        request_contract_hash=req_h,
        response_contract_hash=resp_h,
        operation_contract_hash=op_h,
        execution_mode=config.execution_mode.value,
        evidence_classification="mock_observation",
        org_scope_model=org_out.model.value,
        org_scope_confidence=org_out.confidence.value,
        request_count=ctx.requests_sent,
        page_count=pag.pages_fetched,
        row_count=ctx.stream_row_count,
        completion_status=pag.completeness.value,
        error_classification=ctx.error_classification,
        retry_count=ctx.retries_total,
        quota_state=ctx.last_quota.to_sanitized_dict(),
        duration_ms=elapsed,
        envelope_valid=ctx.last_parsed.envelope_valid if ctx.last_parsed else None,
        field_contract_valid=(
            ctx.last_parsed.field_contract_valid if ctx.last_parsed else None
        ),
    )
    recorder.record(meta)
    registry.mark_mock_tested(ctx.operation.id)

    warnings = list(ctx.warnings)
    if not ctx.operation.live_verified:
        warnings.append(
            f"Operation '{ctx.operation.id}' executed against mock/fixture transport only; "
            "live_verified remains False."
        )
    if ctx.has_unknown_presence_fields:
        warnings.append(
            f"{ctx.unknown_presence_field_count} response row field(s) have "
            "unknown documentation presence."
        )
    if not pag.completed:
        warnings.append(f"Partial/incomplete pagination ({pag.incomplete_reason}).")
    return pag, meta, org_out, tuple(warnings)


def finalize_read_result(
    ctx: _PreparedReadContext,
    *,
    registry: OperationRegistry,
    config: SmartUpConfig,
    recorder: MockEvidenceRecorder,
) -> ReadResult:
    """Stage 18: Assemble materialized ReadResult + sanitized mock telemetry."""
    pag, meta, org_out, warnings = finalize_stream_telemetry(
        ctx,
        registry=registry,
        config=config,
        recorder=recorder,
        enforce_completion=True,
    )
    return ReadResult(
        operation_id=ctx.operation.id,
        rows=tuple(ctx.normalized_rows),
        raw_rows=tuple(ctx.raw_rows),
        unexpected_fields=tuple(ctx.unexpected_rows),
        pages_envelopes=tuple(ctx.envelopes),
        pagination=pag,
        quota=ctx.last_quota,
        org_scope=org_out,
        verification=meta,
        completed=pag.completed,
        warnings=warnings,
    )


def prepare_write_local(
    operation_id: str,
    *,
    payload: dict[str, Any] | list[Any],
    actor: str,
    registry: OperationRegistry,
    config: SmartUpConfig,
    policy: ExecutionPolicyEngine,
) -> WritePreparation:
    """Validate and prepare a write/destructive operation locally without network transport."""
    op = registry.get(operation_id)
    if op.risk not in (OperationRisk.WRITE, OperationRisk.DESTRUCTIVE):
        raise RequestValidationError(
            f"prepare_write expects write or destructive operation; "
            f"'{operation_id}' is {op.risk.value}",
            operation_id=operation_id,
        )
    if payload is None or not isinstance(payload, (dict, list)):
        raise RequestValidationError(
            "Write payload must be a dict "
            "(or list for array-root endpoints such as product_photo_import)",
            operation_id=operation_id,
        )

    errors_list: list[str] = []
    try:
        validate_and_parse_request(op, payload, mode=ContractValidationMode.STRICT_VERIFIED)
    except RequestValidationError as exc:
        raw_errs = exc.details.get("validation_errors")
        errors_list = [str(e) for e in raw_errs] if isinstance(raw_errs, list) else [exc.message]

    project_code = resolve_project_code(op)
    req_h, _, op_h = registry.contract_hashes(op.id)
    canon_dict: dict[str, Any] = (
        payload if isinstance(payload, dict) else {"_array_payload": payload}
    )
    payload_hash = canonical_payload_hash(canon_dict)
    prepared_approval = policy.build_local_write_approval_preview(
        op,
        payload=payload,
        actor=actor,
        project_code=project_code,
    )

    related_reads = tuple(
        cand.id
        for cand in registry.list_operations(module=op.module, risk=OperationRisk.READ)
        if cand.id != op.id
    )[:5]

    return WritePreparation(
        operation_id=op.id,
        risk=op.risk.value,
        method=op.http_method,
        path=op.path,
        api_origin=DEFAULT_BASE_URL,
        project_code=project_code,
        organization=config.organization,
        payload_hash=payload_hash,
        contract_hash=op_h,
        request_schema_hash=req_h,
        validation_valid=(len(errors_list) == 0),
        validation_errors=tuple(errors_list),
        prepared_approval=prepared_approval,
        readback_requirements=related_reads,
        verification_limitations=op.limitations,
        local_preview={
            "operation_id": op.id,
            "method": op.http_method,
            "path": op.path,
            "risk": op.risk.value,
            "payload_hash": payload_hash,
            "contract_hash": op_h,
            "project_code": project_code,
            "approval_required": op.approval_required,
            "sandbox_verified": op.sandbox_verified,
            "readback_verified": op.readback_verified,
            "write_execution_disabled": True,
        },
        write_execution_disabled=True,
        live_activation_enabled=False,
    )
