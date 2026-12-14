"""Bounded, read-only live verification harness for SmartUp API Phase 0.2."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from smartup.auth import SmartUpRuntimeConfig
from smartup.models import ApiVersion, CatalogDocument, OperationRisk, OperationSpec
from smartup.security import SecurityError, sanitize_error_message, validate_api_url


class VerificationOutcome(StrEnum):
    """Per-endpoint verification result classification."""

    PASSED = "passed"
    FAILED = "failed"
    BLOCKED = "blocked"
    SKIPPED = "skipped"
    INCONCLUSIVE = "inconclusive"


@dataclass(frozen=True)
class EndpointCheckResult:
    """Sanitized verification result containing zero tenant rows, IDs, or credentials."""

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

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["outcome"] = self.outcome.value
        return data


def path_project_code(path: str) -> str:
    """Extract SmartUp project segment from '/b/<project>/...'."""
    parts = path.strip("/").split("/")
    if len(parts) >= 2 and parts[0] == "b":
        return parts[1]
    return "trade"


def resolve_project_code(
    operation: OperationSpec,
    *,
    strategy: str = "path",
) -> str:
    """Choose project_code header per F01 resolution strategy ('path' or 'doc_example')."""
    if strategy == "path":
        return path_project_code(operation.path)
    if strategy == "doc_example":
        return operation.required_authentication.headers.get("project_code") or path_project_code(
            operation.path
        )
    raise ValueError(f"Unknown project_code strategy: {strategy!r}")


def build_bounded_read_payload(
    operation: OperationSpec,
    *,
    timezone_name: str = "Asia/Tashkent",
    reference_now: datetime | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Build a minimal 1-day bounded read payload and extra headers without modifying state."""
    tz = ZoneInfo(timezone_name)
    now = reference_now.astimezone(tz) if reference_now else datetime.now(tz)
    start = (now - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    end = start.replace(hour=23, minute=59, second=59)

    dotted_start = start.strftime("%d.%m.%Y %H:%M:%S")
    dotted_end = end.strftime("%d.%m.%Y %H:%M:%S")
    dotted_day = start.strftime("%d.%m.%Y")

    extra_headers: dict[str, str] = {}
    body: dict[str, Any] = {}

    if operation.api_version == ApiVersion.V2_LIST:
        extra_headers["limit"] = "1"
        return body, extra_headers

    if operation.api_version == ApiVersion.V3:
        body["page_number"] = 1

    if operation.path == "/b/trade/txs/tvt/visit:aggregated_export":
        slash_day = start.strftime("%d/%m/%Y")
        return {"from": slash_day, "to": slash_day}, extra_headers

    if operation.path == "/b/anor/api/v2/mkr/reconciliation_acts:export":
        return {
            "begin_date": start.strftime("%Y-%m-%dT%H:%M:%S"),
            "end_date": end.strftime("%Y-%m-%dT%H:%M:%S"),
        }, extra_headers

    root_keys = set(operation.request_schema.root_keys)
    if "limit" in root_keys and "offset" in root_keys:
        body["limit"] = 1
        body["offset"] = 0
        return body, extra_headers

    if "begin_modified_on" in root_keys and "end_modified_on" in root_keys:
        body["begin_modified_on"] = dotted_start
        body["end_modified_on"] = dotted_end
    elif "begin_date" in root_keys and "end_date" in root_keys:
        body["begin_date"] = dotted_day
        body["end_date"] = dotted_day
    elif "delivery_date" in root_keys:
        body["delivery_date"] = dotted_day
    elif "begin_deal_date" in root_keys and "end_deal_date" in root_keys:
        body["begin_deal_date"] = dotted_start
        body["end_deal_date"] = dotted_end

    return body, extra_headers


def _extract_left_limit(payload: dict[str, Any]) -> int | None:
    limits = payload.get("limits")
    if not isinstance(limits, dict):
        return None
    raw = limits.get("left_limit_quant")
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str) and raw.isdigit():
        return int(raw)
    return None


def classify_read_response(
    operation: OperationSpec,
    *,
    http_status: int,
    raw_text: str,
    project_code_used: str,
    latency_ms: int | None = None,
) -> EndpointCheckResult:
    """Classify an HTTP response strictly, rejecting HTTP-200 errors and empty passes."""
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
        )

    if http_status in (401, 403):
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
            notes=f"Access denied or unauthenticated (HTTP {http_status})",
        )

    if http_status == 429:
        return EndpointCheckResult(
            operation_id=operation.id,
            path=operation.path,
            api_version=operation.api_version.value,
            project_code_used=project_code_used,
            outcome=VerificationOutcome.SKIPPED,
            http_status=http_status,
            latency_ms=latency_ms,
            row_count=None,
            has_limits_object=None,
            left_limit_quant=0,
            envelope_keys=[],
            notes="Rate limited (HTTP 429); paused to protect shared quota",
        )

    if http_status != 200:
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
            notes=f"HTTP {http_status}: {sanitize_error_message(raw_text, max_length=160)}",
        )

    try:
        parsed = json.loads(raw_text)
    except ValueError:
        snippet = sanitize_error_message(raw_text, max_length=160)
        outcome = (
            VerificationOutcome.BLOCKED
            if "access" in snippet.lower() or "доступ" in snippet.lower()
            else VerificationOutcome.FAILED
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
            notes=f"HTTP 200 non-JSON application response: {snippet}",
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
        )

    envelope_keys = sorted(str(k) for k in parsed)
    has_limits = isinstance(parsed.get("limits"), dict)
    left_limit = _extract_left_limit(parsed)

    if any(k in parsed for k in ("error_code", "error", "errors")):
        err_detail = sanitize_error_message(
            str(parsed.get("message") or parsed.get("error") or parsed.get("error_code") or ""),
            max_length=160,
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
            has_limits_object=has_limits,
            left_limit_quant=left_limit,
            envelope_keys=envelope_keys,
            notes=f"HTTP 200 application error: {err_detail}",
        )

    primary_key = operation.response_schema.primary_collection_key
    if primary_key is None:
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
            left_limit_quant=left_limit,
            envelope_keys=envelope_keys,
            notes="Catalog lacks primary_collection_key for contract verification",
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
            left_limit_quant=left_limit,
            envelope_keys=envelope_keys,
            notes=f"Expected envelope key '{primary_key}' missing",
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
            left_limit_quant=left_limit,
            envelope_keys=envelope_keys,
            notes=f"Expected list under '{primary_key}', got {type(collection).__name__}",
        )

    row_count = len(collection)
    if row_count == 0:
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
            left_limit_quant=left_limit,
            envelope_keys=envelope_keys,
            notes="Envelope matched but returned 0 rows; row schema unconfirmed",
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
        left_limit_quant=left_limit,
        envelope_keys=envelope_keys,
        notes="Contract envelope and non-empty rows verified",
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


def run_read_verification(
    catalog: CatalogDocument,
    config: SmartUpRuntimeConfig,
    *,
    operation_ids: list[str] | None = None,
    project_code_strategy: str = "path",
    max_requests: int = 10,
    min_remaining_quota: int = 20,
    timeout_seconds: float = 20.0,
    transport: httpx.BaseTransport | None = None,
) -> list[EndpointCheckResult]:
    """Execute bounded read-only checks over selected read endpoints."""
    if config.allow_writes:
        raise SecurityError("Read verification cannot run when allow_writes=True")
    validate_api_url(config.base_url)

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
    quota_exhausted = False

    with httpx.Client(
        base_url=config.base_url,
        verify=True,
        follow_redirects=False,
        timeout=timeout_seconds,
        transport=transport,
    ) as client:
        for op in selected:
            if quota_exhausted or requests_sent >= max_requests:
                results.append(
                    EndpointCheckResult(
                        operation_id=op.id,
                        path=op.path,
                        api_version=op.api_version.value,
                        project_code_used=resolve_project_code(op, strategy=project_code_strategy),
                        outcome=VerificationOutcome.SKIPPED,
                        http_status=None,
                        latency_ms=None,
                        row_count=None,
                        has_limits_object=None,
                        left_limit_quant=None,
                        envelope_keys=[],
                        notes="Skipped due to request budget or shared quota safety floor",
                    )
                )
                continue

            proj = resolve_project_code(op, strategy=project_code_strategy)
            body, extra_hdrs = build_bounded_read_payload(op, timezone_name=config.timezone_name)
            headers = config.build_headers(project_code=proj, extra_headers=extra_hdrs)

            started = time.monotonic()
            try:
                response = client.request(op.http_method, op.path, headers=headers, json=body)
                elapsed_ms = int((time.monotonic() - started) * 1000)
                requests_sent += 1
            except httpx.HTTPError as exc:
                elapsed_ms = int((time.monotonic() - started) * 1000)
                requests_sent += 1
                results.append(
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
                        notes=(
                            "Transport error: "
                            f"{sanitize_error_message(str(exc), max_length=160)}"
                        ),
                    )
                )
                continue

            res = classify_read_response(
                op,
                http_status=response.status_code,
                raw_text=response.text,
                project_code_used=proj,
                latency_ms=elapsed_ms,
            )
            results.append(res)

            if res.outcome == VerificationOutcome.BLOCKED and res.http_status == 401:
                # Stop immediately on invalid/expired credentials instead of burning requests
                quota_exhausted = True
            elif (
                res.left_limit_quant is not None
                and res.left_limit_quant <= min_remaining_quota
            ):
                quota_exhausted = True

    return results
