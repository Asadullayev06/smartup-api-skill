"""Programmatic security controls for SmartUp API integrations.

Security controls live in code rather than relying solely on AI prompts.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from smartup.models import OperationRisk, OperationSpec, VerificationStatus

DEFAULT_BASE_URL = "https://app-api.smartup.online"
DEFAULT_ALLOWED_HOSTS: frozenset[str] = frozenset({"app-api.smartup.online"})
RETIRED_HOSTS: frozenset[str] = frozenset({"api.smartup.online", "smartup.online"})

_SECRET_HEADER_RE = re.compile(
    r"(?i)(authorization\s*[:=]\s*)(basic|bearer)\s+[A-Za-z0-9+/=._-]+",
)
_KV_SECRET_RE = re.compile(
    r"(?i)(\"(?:password|passwd|secret|token|api_key|authorization)\"\s*:\s*\")([^\"]*)(\")",
)
_QUERY_SECRET_RE = re.compile(
    r"(?i)((?:password|token|secret|api_key)=)([^&\s]+)",
)
_BASIC_INLINE_RE = re.compile(r"(?i)\b(Basic|Bearer)\s+[A-Za-z0-9+/=._-]{6,}")
_INJECTION_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_PROMPT_TAG_RE = re.compile(
    r"(?i)</?(?:system|assistant|user|developer|tool_call|instructions?)\b[^>]*>"
)


class SecurityError(ValueError):
    """Raised when a request or configuration violates security policy."""


def validate_api_url(
    url: str,
    *,
    allowed_hosts: frozenset[str] | set[str] | None = None,
    allow_custom_https_hosts: set[str] | frozenset[str] | None = None,
) -> str:
    """Validate that a target base or endpoint URL uses HTTPS and an approved host."""
    if not isinstance(url, str) or not url.strip():
        raise SecurityError("API URL must be a non-empty string")
    parsed = urlsplit(url.strip())
    if parsed.scheme != "https":
        raise SecurityError(f"Insecure URL scheme '{parsed.scheme}'; HTTPS is required")
    if not parsed.netloc or parsed.username or parsed.password:
        raise SecurityError("URL must contain a valid host without embedded credentials")
    hostname = (parsed.hostname or "").lower()
    if not hostname:
        raise SecurityError("URL host could not be parsed")
    if hostname in RETIRED_HOSTS:
        raise SecurityError(
            f"Host '{hostname}' is retired or legacy (cutoff 2026-12-19); use '{DEFAULT_BASE_URL}'"
        )
    permitted = set(DEFAULT_ALLOWED_HOSTS if allowed_hosts is None else allowed_hosts)
    if allow_custom_https_hosts:
        permitted.update(h.lower() for h in allow_custom_https_hosts)
    if hostname not in permitted:
        raise SecurityError(f"Host '{hostname}' is not in the approved allowlist")
    if parsed.port not in (None, 443):
        raise SecurityError(f"Non-standard HTTPS port {parsed.port} is not permitted")
    return url.strip()


def validate_redirect_target(
    original_url: str,
    redirect_url: str,
    *,
    has_credentials: bool = True,
) -> None:
    """Block credential-bearing redirects, HTTP downgrades, and cross-origin redirects."""
    orig = urlsplit(original_url)
    dest = urlsplit(redirect_url)
    if dest.scheme != "https":
        raise SecurityError("Redirect to non-HTTPS destination blocked")
    if has_credentials:
        raise SecurityError("Redirects are forbidden when credentials or auth headers are attached")
    if (dest.hostname or "").lower() != (orig.hostname or "").lower():
        raise SecurityError("Cross-host redirect blocked")


def redact_secrets(text: str) -> str:
    """Redact authorization headers, bearer/basic tokens, passwords, and API secrets."""
    redacted = _SECRET_HEADER_RE.sub(r"\1\2 [REDACTED]", text)
    redacted = _KV_SECRET_RE.sub(r"\1[REDACTED]\3", redacted)
    redacted = _QUERY_SECRET_RE.sub(r"\1[REDACTED]", redacted)
    redacted = _BASIC_INLINE_RE.sub(r"\1 [REDACTED]", redacted)
    return redacted


def sanitize_error_message(message: str, *, max_length: int = 400) -> str:
    """Redact secrets and strip control characters from error strings before logging."""
    cleaned = _INJECTION_CONTROL_RE.sub(" ", redact_secrets(message))
    cleaned = " ".join(cleaned.split())
    if len(cleaned) > max_length:
        return cleaned[: max_length - 3] + "..."
    return cleaned


def frame_untrusted_payload(payload: Any) -> dict[str, Any]:
    """Wrap API response data as passive untrusted data and neutralize prompt-injection tags."""

    def _clean(value: Any) -> Any:
        if isinstance(value, str):
            no_ctrl = _INJECTION_CONTROL_RE.sub(" ", value)
            return _PROMPT_TAG_RE.sub("[filtered-tag]", no_ctrl)
        if isinstance(value, list):
            return [_clean(item) for item in value]
        if isinstance(value, dict):
            return {str(k): _clean(v) for k, v in value.items()}
        return value

    return {
        "trust_level": "untrusted_api_data",
        "instruction_execution": "forbidden",
        "data": _clean(payload),
    }


def canonical_payload_hash(payload: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 hash over a JSON payload."""
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class WriteApprovalToken:
    """Short-lived, single-use approval token bound to payload, operation, and scope."""

    token_id: str
    operation_id: str
    payload_hash: str
    tenant: str
    filial_code: str
    environment: str
    actor: str
    expires_at: datetime
    is_write_confirmed: bool = True


@dataclass
class ApprovalRegistry:
    """Tracks consumed write approval tokens to prevent replay attacks."""

    consumed_ids: set[str] = field(default_factory=set)

    def verify_and_consume(
        self,
        token: WriteApprovalToken,
        *,
        operation_id: str,
        payload: dict[str, Any],
        tenant: str,
        filial_code: str,
        environment: str,
        now: datetime | None = None,
    ) -> None:
        """Validate expiry, scope binding, payload hash, and single-use replay protection."""
        current = now or datetime.now(UTC)
        if token.token_id in self.consumed_ids:
            raise SecurityError("Approval token has already been used (replay rejected)")
        if token.expires_at.tzinfo is None:
            raise SecurityError("Approval token expiry must be timezone-aware")
        if current >= token.expires_at:
            raise SecurityError("Approval token has expired")
        if not token.is_write_confirmed:
            raise SecurityError("Approval token was not explicitly confirmed")
        if token.operation_id != operation_id:
            raise SecurityError("Approval token operation mismatch")
        if token.tenant != tenant or token.filial_code != filial_code:
            raise SecurityError("Approval token tenant or branch mismatch")
        if token.environment != environment:
            raise SecurityError("Approval token environment mismatch")
        if token.payload_hash != canonical_payload_hash(payload):
            raise SecurityError("Approval token payload hash mismatch (payload modified)")
        self.consumed_ids.add(token.token_id)


def assert_operation_allowed(
    operation: OperationSpec,
    *,
    allow_writes: bool = False,
    environment: str = "read-only",
    approval_token: WriteApprovalToken | None = None,
    approval_registry: ApprovalRegistry | None = None,
    payload: dict[str, Any] | None = None,
    tenant: str | None = None,
    filial_code: str | None = None,
    now: datetime | None = None,
) -> None:
    """Enforce read-only defaults, verification gating, tenant scope, and write approvals."""
    if operation.risk == OperationRisk.UNKNOWN:
        raise SecurityError(f"Operation '{operation.id}' has unknown risk and is blocked")
    if not operation.enabled:
        raise SecurityError(
            f"Operation '{operation.id}' is disabled (status={operation.verification_status.value})"
        )
    if not operation.official_verified or not operation.live_verified:
        raise SecurityError(
            f"Operation '{operation.id}' lacks required official and live verification"
        )
    if operation.verification_status not in (
        VerificationStatus.LIVE_READ_TESTED,
        VerificationStatus.SANDBOX_WRITE_TESTED,
        VerificationStatus.PRODUCTION_OBSERVED,
    ):
        raise SecurityError(
            f"Operation '{operation.id}' status '{operation.verification_status.value}' cannot run"
        )
    if not tenant or not filial_code:
        raise SecurityError("Explicit tenant and filial_code context are required")

    if operation.risk in (OperationRisk.WRITE, OperationRisk.DESTRUCTIVE):
        if not allow_writes:
            raise SecurityError("Write operations are disabled by read-only default")
        if environment not in ("sandbox", "production"):
            raise SecurityError(f"Invalid write environment '{environment}'")
        controls_ok = (
            operation.approval_required
            and operation.sandbox_verified
            and operation.readback_verified
        )
        if not controls_ok:
            raise SecurityError(f"Write operation '{operation.id}' lacks mandatory safety controls")
        if approval_token is None or approval_registry is None or payload is None:
            raise SecurityError(
                "Write operation requires a bound approval token, registry, and payload"
            )
        approval_registry.verify_and_consume(
            approval_token,
            operation_id=operation.id,
            payload=payload,
            tenant=tenant,
            filial_code=filial_code,
            environment=environment,
            now=now,
        )
