"""Structured, sanitized exception hierarchy for the SmartUp Python SDK."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from smartup.security import sanitize_error_message


class SmartUpError(Exception):
    """Base SDK exception exposing sanitized structured diagnostics without credentials."""

    default_classification = "smartup_error"
    default_retryable = False

    def __init__(
        self,
        message: str,
        *,
        operation_id: str | None = None,
        http_status: int | None = None,
        error_classification: str | None = None,
        retryable: bool | None = None,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        safe_msg = sanitize_error_message(message, max_length=320)
        super().__init__(safe_msg)
        self.message = safe_msg
        self.operation_id = operation_id
        self.http_status = http_status
        self.error_classification = error_classification or self.default_classification
        self.retryable = self.default_retryable if retryable is None else retryable
        self.details: dict[str, Any] = _sanitize_details(details)

    def to_sanitized_dict(self) -> dict[str, Any]:
        """Return safe error metadata suitable for logs and telemetry."""
        return {
            "error_type": type(self).__name__,
            "error_classification": self.error_classification,
            "operation_id": self.operation_id,
            "http_status": self.http_status,
            "retryable": self.retryable,
            "message": self.message,
            "details": dict(self.details),
        }


def _sanitize_details(details: Mapping[str, Any] | None) -> dict[str, Any]:
    if not details:
        return {}
    sensitive_keys = {
        "password",
        "secret",
        "token",
        "authorization",
        "api_key",
        "filial_id",
        "filial_code",
        "tenant_id",
        "username",
        "raw_body",
    }
    clean: dict[str, Any] = {}
    for k, v in details.items():
        key_l = str(k).lower()
        if any(s in key_l for s in sensitive_keys):
            clean[str(k)] = "<redacted>"
        elif isinstance(v, str):
            clean[str(k)] = sanitize_error_message(v, max_length=160)
        elif isinstance(v, (int, float, bool)) or v is None:
            clean[str(k)] = v
        elif isinstance(v, (list, tuple)):
            clean[str(k)] = [
                sanitize_error_message(str(item), max_length=80)
                if isinstance(item, str)
                else item
                for item in list(v)[:20]
                if isinstance(item, (str, int, float, bool)) or item is None
            ]
        else:
            clean[str(k)] = type(v).__name__
    return clean


class ConfigurationError(SmartUpError):
    """Invalid or incomplete SDK configuration."""

    default_classification = "configuration_error"


class AuthenticationError(SmartUpError):
    """Authentication failure or invalid credential provider usage."""

    default_classification = "auth_unauthenticated"


class PermissionDeniedError(SmartUpError):
    """Account lacks external API permission or endpoint access."""

    default_classification = "auth_forbidden"


class OperationUnavailableError(SmartUpError):
    """Unknown, unsupported, disabled, or policy-blocked operation."""

    default_classification = "operation_unavailable"


class RequestValidationError(SmartUpError):
    """Request payload failed hierarchical contract or parameter checks."""

    default_classification = "request_validation_error"


class ResponseValidationError(SmartUpError):
    """Response envelope or row schema failed contract validation."""

    default_classification = "field_schema_mismatch"


class ApplicationError(SmartUpError):
    """SmartUp returned an application-level error inside an HTTP 200 payload."""

    default_classification = "app_error_json"


class OrganizationScopeError(SmartUpError):
    """Organization isolation violation, missing scope, or multi-org leak."""

    default_classification = "org_scope_mismatch"


class IncidentSuspensionError(OrganizationScopeError):
    """Execution halted because an unresolved org-scope incident lock is active."""

    default_classification = "org_scope_suspension_active"


class QuotaExceededError(SmartUpError):
    """Configured quota floor reached or upstream returned HTTP 429 rate limiting."""

    default_classification = "rate_limited"
    default_retryable = True


class UnknownQuotaStateError(SmartUpError):
    """Quota metadata missing or invalid when known quota state is required."""

    default_classification = "quota_unknown_or_low"


class PaginationError(SmartUpError):
    """Pagination cursor cycle, duplicate page, or unsupported pagination state."""

    default_classification = "pagination_error"


class IncompleteExportError(PaginationError):
    """Bounded pagination finished partially without authoritative completion."""

    default_classification = "incomplete_export"


class TransportError(SmartUpError):
    """Network, TLS, DNS, or connection transport failure."""

    default_classification = "transport_error"
    default_retryable = True


class RequestTimeoutError(TransportError):
    """Request exceeded configured timeout."""

    default_classification = "request_timeout"
    default_retryable = True


class RedirectRejectedError(TransportError):
    """HTTP 3xx redirect blocked to prevent credential leakage or host downgrade."""

    default_classification = "http_redirect"
    default_retryable = False


class ApprovalRequiredError(SmartUpError):
    """Operation requires explicit signed human approval binding."""

    default_classification = "approval_required"


class WriteExecutionDisabledError(SmartUpError):
    """Write/destructive network execution is disabled by alpha/SDK policy."""

    default_classification = "write_execution_disabled"
