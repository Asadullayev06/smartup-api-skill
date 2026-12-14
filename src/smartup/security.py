"""Programmatic security controls for SmartUp API integrations.

Security controls live in code rather than relying solely on AI prompts.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from smartup.models import OperationRisk, OperationSpec

DEFAULT_BASE_URL = "https://app-api.smartup.online"
DEFAULT_ALLOWED_HOSTS: frozenset[str] = frozenset({"app-api.smartup.online"})
RETIRED_HOSTS: frozenset[str] = frozenset({"api.smartup.online", "smartup.online"})
LEGACY_HOST_CUTOFF_DATE = date(2026, 12, 19)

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


@dataclass(frozen=True)
class MigrationDiagnosticPolicy:
    """Separate, strictly gated policy for legacy-host migration diagnostics (F02).

    Regular runtime API calls must always use ``validate_api_url()`` which blocks
    retired/legacy hosts unconditionally. This policy permits diagnostics against a
    legacy host only when explicitly opted in, read-only, pre-cutoff, and without
    credential-bearing redirects.
    """

    allow_legacy_diagnostics: bool = False
    allow_authenticated_reads: bool = False
    cutoff_date: date = LEGACY_HOST_CUTOFF_DATE

    def validate_legacy_target(
        self,
        url: str,
        *,
        operation_risk: OperationRisk = OperationRisk.READ,
        with_credentials: bool = False,
        today: date | None = None,
    ) -> str:
        """Validate a legacy-host target under strict migration diagnostic rules."""
        if not self.allow_legacy_diagnostics:
            raise SecurityError(
                "Legacy-host migration diagnostics are disabled by default (F02)"
            )
        if operation_risk != OperationRisk.READ:
            raise SecurityError(
                "Legacy-host migration diagnostic policy only allows read-only checks"
            )
        if with_credentials and not self.allow_authenticated_reads:
            raise SecurityError(
                "Authenticated legacy-host requests are disabled by migration policy"
            )
        check_date = today or datetime.now(UTC).date()
        if check_date > self.cutoff_date:
            raise SecurityError(
                f"Legacy-host diagnostic window expired on {self.cutoff_date.isoformat()}"
            )
        if not isinstance(url, str) or not url.strip():
            raise SecurityError("Diagnostic URL must be a non-empty string")
        parsed = urlsplit(url.strip())
        if parsed.scheme != "https":
            raise SecurityError(f"Insecure URL scheme '{parsed.scheme}'; HTTPS is required")
        if not parsed.netloc or parsed.username or parsed.password:
            raise SecurityError("URL must contain a valid host without embedded credentials")
        hostname = (parsed.hostname or "").lower()
        if hostname not in RETIRED_HOSTS:
            raise SecurityError(
                f"Host '{hostname}' is not a known legacy host; use validate_api_url()"
            )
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
class PreparedWriteApproval:
    """Unsigned preparation artifact produced before explicit human confirmation (F27)."""

    operation_id: str
    contract_hash: str
    http_method: str
    path: str
    api_origin: str
    project_code: str
    tenant: str
    filial_id: str
    filial_code: str
    environment: str
    payload_hash: str
    actor: str
    prepared_at: datetime


@dataclass(frozen=True)
class WriteApprovalToken:
    """Short-lived, single-use, cryptographically signed approval token (F03, F04, F27)."""

    token_id: str
    operation_id: str
    payload_hash: str
    tenant: str
    filial_code: str
    environment: str
    actor: str
    expires_at: datetime
    issued_at: datetime | None = None
    issuer: str = ""
    signature: str = ""
    is_write_confirmed: bool = False
    api_origin: str = DEFAULT_BASE_URL
    project_code: str = ""
    filial_id: str = ""
    contract_hash: str = ""
    http_method: str = ""
    path: str = ""
    nonce: str = ""


def _canonical_token_signing_bytes(token: WriteApprovalToken) -> bytes:
    if token.issued_at is None or token.issued_at.tzinfo is None:
        raise SecurityError("Approval token issued_at must be timezone-aware")
    if token.expires_at.tzinfo is None:
        raise SecurityError("Approval token expiry must be timezone-aware")
    material = {
        "token_id": token.token_id,
        "nonce": token.nonce or token.token_id,
        "operation_id": token.operation_id,
        "contract_hash": token.contract_hash,
        "http_method": token.http_method,
        "path": token.path,
        "api_origin": token.api_origin,
        "project_code": token.project_code,
        "payload_hash": token.payload_hash,
        "tenant": token.tenant,
        "filial_id": token.filial_id,
        "filial_code": token.filial_code,
        "environment": token.environment,
        "actor": token.actor,
        "issued_at": token.issued_at.astimezone(UTC).isoformat(),
        "expires_at": token.expires_at.astimezone(UTC).isoformat(),
        "issuer": token.issuer,
        "is_write_confirmed": token.is_write_confirmed,
    }
    return json.dumps(material, sort_keys=True, separators=(",", ":")).encode("utf-8")


def prepare_write_approval(
    operation: OperationSpec,
    *,
    payload: dict[str, Any],
    tenant: str,
    filial_id: str,
    filial_code: str,
    environment: str,
    actor: str,
    api_origin: str = DEFAULT_BASE_URL,
    project_code: str | None = None,
    now: datetime | None = None,
) -> PreparedWriteApproval:
    """Prepare an unsigned F27 approval summary before explicit human confirmation."""
    from smartup.catalog import compute_operation_contract_hash

    validate_api_url(api_origin)
    if not tenant.strip() or not filial_id.strip() or not filial_code.strip():
        raise SecurityError("tenant, filial_id, and filial_code are required for write preparation")
    if not actor.strip():
        raise SecurityError("Non-empty actor is required for write preparation")
    if environment not in ("sandbox", "production"):
        raise SecurityError(f"Invalid write environment '{environment}'")
    resolved_project = (
        project_code
        or operation.required_authentication.headers.get("project_code")
        or ""
    ).strip()
    if not resolved_project:
        raise SecurityError("project_code binding is required for write preparation")
    return PreparedWriteApproval(
        operation_id=operation.id,
        contract_hash=compute_operation_contract_hash(operation),
        http_method=operation.http_method,
        path=operation.path,
        api_origin=api_origin.strip(),
        project_code=resolved_project,
        tenant=tenant.strip(),
        filial_id=filial_id.strip(),
        filial_code=filial_code.strip(),
        environment=environment,
        payload_hash=canonical_payload_hash(payload),
        actor=actor.strip(),
        prepared_at=(now or datetime.now(UTC)).astimezone(UTC),
    )


@dataclass(frozen=True)
class ApprovalAuthority:
    """Trusted HMAC-SHA256 issuer and verifier for write approval tokens (F04, F27)."""

    issuer_id: str
    _signing_key: bytes

    def __post_init__(self) -> None:
        if not self.issuer_id.strip():
            raise SecurityError("ApprovalAuthority issuer_id must be non-empty")
        if not isinstance(self._signing_key, bytes) or len(self._signing_key) < 16:
            raise SecurityError("ApprovalAuthority signing key must be at least 16 bytes")

    def __repr__(self) -> str:
        return f"ApprovalAuthority(issuer_id={self.issuer_id!r}, signing_key='<redacted>')"

    def issue_token(
        self,
        *,
        token_id: str,
        operation_id: str,
        payload: dict[str, Any],
        tenant: str,
        filial_code: str,
        environment: str,
        actor: str,
        is_write_confirmed: bool,
        ttl_seconds: int = 300,
        now: datetime | None = None,
        api_origin: str = DEFAULT_BASE_URL,
        project_code: str = "",
        filial_id: str = "",
        contract_hash: str = "",
        http_method: str = "",
        path: str = "",
        nonce: str = "",
    ) -> WriteApprovalToken:
        """Issue a bound, single-use, HMAC-signed write approval token (explicit confirmation)."""
        if is_write_confirmed is not True:
            raise SecurityError(
                "Explicit human confirmation (is_write_confirmed=True) is required (F27)"
            )
        resolved_nonce = nonce.strip() or token_id.strip()
        if not token_id.strip() or not actor.strip() or not resolved_nonce:
            raise SecurityError("token_id, nonce, and actor must be non-empty")
        if ttl_seconds <= 0 or ttl_seconds > 3600:
            raise SecurityError("Approval token TTL must be between 1 and 3600 seconds")
        validate_api_url(api_origin)
        issued = (now or datetime.now(UTC)).astimezone(UTC)
        expires = issued + timedelta(seconds=ttl_seconds)
        unsigned = WriteApprovalToken(
            token_id=token_id.strip(),
            operation_id=operation_id,
            payload_hash=canonical_payload_hash(payload),
            tenant=tenant,
            filial_code=filial_code,
            environment=environment,
            actor=actor.strip(),
            expires_at=expires,
            issued_at=issued,
            issuer=self.issuer_id,
            signature="",
            is_write_confirmed=True,
            api_origin=api_origin.strip(),
            project_code=project_code.strip(),
            filial_id=filial_id.strip(),
            contract_hash=contract_hash.strip(),
            http_method=http_method.strip().upper(),
            path=path.strip(),
            nonce=resolved_nonce,
        )
        sig = hmac.new(
            self._signing_key,
            _canonical_token_signing_bytes(unsigned),
            hashlib.sha256,
        ).hexdigest()
        return WriteApprovalToken(
            token_id=unsigned.token_id,
            operation_id=unsigned.operation_id,
            payload_hash=unsigned.payload_hash,
            tenant=unsigned.tenant,
            filial_code=unsigned.filial_code,
            environment=unsigned.environment,
            actor=unsigned.actor,
            expires_at=unsigned.expires_at,
            issued_at=unsigned.issued_at,
            issuer=unsigned.issuer,
            signature=sig,
            is_write_confirmed=True,
            api_origin=unsigned.api_origin,
            project_code=unsigned.project_code,
            filial_id=unsigned.filial_id,
            contract_hash=unsigned.contract_hash,
            http_method=unsigned.http_method,
            path=unsigned.path,
            nonce=unsigned.nonce,
        )

    def verify_signature(self, token: WriteApprovalToken) -> None:
        """Verify token issuer and HMAC-SHA256 signature."""
        if token.issuer != self.issuer_id:
            raise SecurityError("Approval token issuer is untrusted or mismatched")
        if not token.signature:
            raise SecurityError("Approval token missing trusted signature")
        expected = hmac.new(
            self._signing_key,
            _canonical_token_signing_bytes(token),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(expected, token.signature):
            raise SecurityError("Approval token signature invalid (forged or tampered)")


@dataclass(frozen=True)
class TrustedApprovalBoundary:
    """Application-configured signing boundary separating agents from key ownership (F27)."""

    _authority: ApprovalAuthority
    authorized_actors: frozenset[str] = field(default_factory=frozenset)
    expected_issuer_id: str = ""

    def __post_init__(self) -> None:
        if self.expected_issuer_id and self._authority.issuer_id != self.expected_issuer_id:
            raise SecurityError("TrustedApprovalBoundary issuer configuration mismatch")

    @classmethod
    def from_bootstrap_secret(
        cls,
        *,
        issuer_id: str,
        signing_key: bytes,
        authorized_actors: set[str] | frozenset[str] = frozenset(),
    ) -> TrustedApprovalBoundary:
        """Construct the trusted application-layer issuer outside calling-agent control."""
        return cls(
            _authority=ApprovalAuthority(issuer_id=issuer_id, _signing_key=signing_key),
            authorized_actors=frozenset(a.strip() for a in authorized_actors if a.strip()),
            expected_issuer_id=issuer_id,
        )

    @property
    def issuer_id(self) -> str:
        return self._authority.issuer_id

    def verify_token_authority(self, authority: ApprovalAuthority) -> None:
        """Reject caller-injected authorities not matching the trusted application boundary."""
        if authority is not self._authority:
            raise SecurityError(
                "Untrusted ApprovalAuthority supplied outside TrustedApprovalBoundary (F27)"
            )

    def issue_from_prepared(
        self,
        prepared: PreparedWriteApproval,
        *,
        token_id: str,
        nonce: str,
        is_write_confirmed: bool,
        ttl_seconds: int = 300,
        now: datetime | None = None,
    ) -> WriteApprovalToken:
        """Mint a fully bound token exclusively from a prepared confirmation summary."""
        if is_write_confirmed is not True:
            raise SecurityError(
                "Explicit write confirmation (is_write_confirmed=True) is required before issuance"
            )
        if self.authorized_actors and prepared.actor not in self.authorized_actors:
            raise SecurityError("Actor is not authorized inside TrustedApprovalBoundary")
        if not token_id.strip() or not nonce.strip():
            raise SecurityError("Unique non-empty token_id and nonce are required")
        if ttl_seconds <= 0 or ttl_seconds > 3600:
            raise SecurityError("Approval token TTL must be between 1 and 3600 seconds")
        issued = (now or datetime.now(UTC)).astimezone(UTC)
        expires = issued + timedelta(seconds=ttl_seconds)
        unsigned = WriteApprovalToken(
            token_id=token_id.strip(),
            operation_id=prepared.operation_id,
            payload_hash=prepared.payload_hash,
            tenant=prepared.tenant,
            filial_code=prepared.filial_code,
            environment=prepared.environment,
            actor=prepared.actor,
            expires_at=expires,
            issued_at=issued,
            issuer=self._authority.issuer_id,
            signature="",
            is_write_confirmed=True,
            api_origin=prepared.api_origin,
            project_code=prepared.project_code,
            filial_id=prepared.filial_id,
            contract_hash=prepared.contract_hash,
            http_method=prepared.http_method,
            path=prepared.path,
            nonce=nonce.strip(),
        )
        sig = hmac.new(
            self._authority._signing_key,
            _canonical_token_signing_bytes(unsigned),
            hashlib.sha256,
        ).hexdigest()
        return WriteApprovalToken(
            token_id=unsigned.token_id,
            operation_id=unsigned.operation_id,
            payload_hash=unsigned.payload_hash,
            tenant=unsigned.tenant,
            filial_code=unsigned.filial_code,
            environment=unsigned.environment,
            actor=unsigned.actor,
            expires_at=unsigned.expires_at,
            issued_at=unsigned.issued_at,
            issuer=unsigned.issuer,
            signature=sig,
            is_write_confirmed=True,
            api_origin=unsigned.api_origin,
            project_code=unsigned.project_code,
            filial_id=unsigned.filial_id,
            contract_hash=unsigned.contract_hash,
            http_method=unsigned.http_method,
            path=unsigned.path,
            nonce=unsigned.nonce,
        )


@dataclass
class ApprovalRegistry:
    """Tracks consumed and revoked tokens with optional SQLite durable store (F04, F27)."""

    storage_path: Path | None = None
    consumed_ids: set[str] = field(default_factory=set)
    consumed_nonces: set[str] = field(default_factory=set)
    revoked_ids: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        if self.storage_path is not None:
            self.storage_path.parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(self.storage_path) as conn:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS consumed_approvals ("
                    "token_id TEXT PRIMARY KEY, "
                    "nonce TEXT, "
                    "operation_id TEXT NOT NULL, "
                    "actor TEXT NOT NULL, "
                    "consumed_at TEXT NOT NULL)"
                )
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS revoked_approvals ("
                    "token_id TEXT PRIMARY KEY, "
                    "revoked_by TEXT NOT NULL, "
                    "reason TEXT NOT NULL, "
                    "revoked_at TEXT NOT NULL)"
                )
                conn.commit()

    def revoke_token(
        self,
        token_id: str,
        *,
        revoked_by: str,
        reason: str,
        now: datetime | None = None,
    ) -> None:
        """Durably revoke an unused approval token prior to execution (F27)."""
        if not token_id.strip() or not revoked_by.strip():
            raise SecurityError("token_id and revoked_by are required for revocation")
        when = (now or datetime.now(UTC)).astimezone(UTC).isoformat()
        if self.storage_path is None:
            self.revoked_ids.add(token_id.strip())
            return
        with sqlite3.connect(self.storage_path) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO revoked_approvals "
                "(token_id, revoked_by, reason, revoked_at) VALUES (?, ?, ?, ?)",
                (token_id.strip(), revoked_by.strip(), reason.strip(), when),
            )
            conn.commit()

    def _is_revoked_durable(self, token_id: str) -> bool:
        if self.storage_path is None:
            return token_id in self.revoked_ids
        with sqlite3.connect(self.storage_path) as conn:
            row = conn.execute(
                "SELECT 1 FROM revoked_approvals WHERE token_id = ?",
                (token_id,),
            ).fetchone()
            return row is not None

    def _is_consumed_durable(self, token_id: str, nonce: str) -> bool:
        if self.storage_path is None:
            return token_id in self.consumed_ids or (bool(nonce) and nonce in self.consumed_nonces)
        with sqlite3.connect(self.storage_path) as conn:
            row = conn.execute(
                "SELECT 1 FROM consumed_approvals "
                "WHERE token_id = ? OR (nonce IS NOT NULL AND nonce = ?)",
                (token_id, nonce),
            ).fetchone()
            return row is not None

    def _mark_consumed_durable(self, token: WriteApprovalToken, current: datetime) -> None:
        resolved_nonce = token.nonce or token.token_id
        if self.storage_path is None:
            self.consumed_ids.add(token.token_id)
            self.consumed_nonces.add(resolved_nonce)
            return
        with sqlite3.connect(self.storage_path) as conn:
            try:
                conn.execute(
                    "INSERT INTO consumed_approvals "
                    "(token_id, nonce, operation_id, actor, consumed_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        token.token_id,
                        resolved_nonce,
                        token.operation_id,
                        token.actor,
                        current.astimezone(UTC).isoformat(),
                    ),
                )
                conn.commit()
            except sqlite3.IntegrityError as exc:
                raise SecurityError(
                    "Approval token has already been used (replay rejected)"
                ) from exc

    def verify_and_consume(
        self,
        token: WriteApprovalToken,
        *,
        operation_id: str,
        payload: dict[str, Any],
        tenant: str,
        filial_code: str,
        environment: str,
        actor: str,
        authority: ApprovalAuthority | None = None,
        trusted_boundary: TrustedApprovalBoundary | None = None,
        api_origin: str | None = None,
        project_code: str | None = None,
        filial_id: str | None = None,
        contract_hash: str | None = None,
        http_method: str | None = None,
        path: str | None = None,
        now: datetime | None = None,
    ) -> None:
        """Validate issuer boundary, signature, actor, revocation, expiry, bindings, and replay."""
        effective_authority = authority
        if trusted_boundary is not None:
            if effective_authority is None:
                effective_authority = trusted_boundary._authority
            else:
                trusted_boundary.verify_token_authority(effective_authority)
        if effective_authority is None:
            raise SecurityError("Trusted ApprovalAuthority or TrustedApprovalBoundary is required")
        effective_authority.verify_signature(token)

        current = (now or datetime.now(UTC)).astimezone(UTC)
        if not actor.strip() or not token.actor.strip():
            raise SecurityError("Approval token requires a non-empty actor")
        if token.actor != actor:
            raise SecurityError("Approval token actor mismatch")
        if self._is_revoked_durable(token.token_id):
            raise SecurityError("Approval token has been revoked")
        resolved_nonce = token.nonce or token.token_id
        if not resolved_nonce:
            raise SecurityError("Approval token requires a non-empty unique nonce")
        if self._is_consumed_durable(token.token_id, resolved_nonce):
            raise SecurityError("Approval token has already been used (replay rejected)")
        if token.issued_at is None or token.issued_at.tzinfo is None:
            raise SecurityError("Approval token issued_at must be timezone-aware")
        if token.expires_at.tzinfo is None:
            raise SecurityError("Approval token expiry must be timezone-aware")
        if current < token.issued_at:
            raise SecurityError("Approval token is not yet valid")
        if current >= token.expires_at:
            raise SecurityError("Approval token has expired")
        if token.is_write_confirmed is not True:
            raise SecurityError("Approval token was not explicitly confirmed")
        if token.operation_id != operation_id:
            raise SecurityError("Approval token operation mismatch")
        if token.tenant != tenant or token.filial_code != filial_code:
            raise SecurityError("Approval token tenant or branch mismatch")
        if token.environment != environment:
            raise SecurityError("Approval token environment mismatch")
        if api_origin is not None and token.api_origin != api_origin:
            raise SecurityError("Approval token api_origin mismatch")
        if project_code is not None and token.project_code and token.project_code != project_code:
            raise SecurityError("Approval token project_code mismatch")
        if project_code is not None and not token.project_code:
            raise SecurityError("Approval token missing bound project_code")
        if filial_id is not None and token.filial_id and token.filial_id != filial_id:
            raise SecurityError("Approval token filial_id mismatch")
        if filial_id is not None and not token.filial_id:
            raise SecurityError("Approval token missing bound filial_id")
        if contract_hash is not None and token.contract_hash != contract_hash:
            raise SecurityError("Approval token contract_hash mismatch")
        if http_method is not None and token.http_method and token.http_method != http_method:
            raise SecurityError("Approval token http_method mismatch")
        if http_method is not None and not token.http_method:
            raise SecurityError("Approval token missing bound http_method")
        if path is not None and token.path and token.path != path:
            raise SecurityError("Approval token path mismatch")
        if path is not None and not token.path:
            raise SecurityError("Approval token missing bound path")
        if token.payload_hash != canonical_payload_hash(payload):
            raise SecurityError("Approval token payload hash mismatch (payload modified)")
        self._mark_consumed_durable(token, current)


def assert_operation_allowed(
    operation: OperationSpec,
    *,
    allow_writes: bool = False,
    write_transport_enabled: bool = False,
    environment: str = "read-only",
    approval_token: WriteApprovalToken | None = None,
    approval_registry: ApprovalRegistry | None = None,
    approval_authority: ApprovalAuthority | None = None,
    trusted_boundary: TrustedApprovalBoundary | None = None,
    payload: dict[str, Any] | None = None,
    tenant: str | None = None,
    filial_id: str | None = None,
    filial_code: str | None = None,
    api_origin: str = DEFAULT_BASE_URL,
    project_code: str | None = None,
    actor: str | None = None,
    now: datetime | None = None,
) -> None:
    """Enforce F28 runtime evidence validation, read-only defaults, and F27 approval bindings."""
    from smartup.catalog import compute_operation_contract_hash, validate_operation_activation

    validate_api_url(api_origin)
    activation_errors = validate_operation_activation(
        operation,
        environment=environment if environment in ("sandbox", "production") else None,
        require_enabled=True,
    )
    if activation_errors:
        raise SecurityError(
            f"Operation '{operation.id}' failed runtime activation enforcement: "
            + "; ".join(activation_errors)
        )
    if not tenant or not filial_code:
        raise SecurityError("Explicit tenant and filial_code context are required")

    if operation.risk in (OperationRisk.WRITE, OperationRisk.DESTRUCTIVE):
        if not (allow_writes or write_transport_enabled):
            raise SecurityError("Write operations are disabled by read-only default")
        if environment not in ("sandbox", "production"):
            raise SecurityError(f"Invalid write environment '{environment}'")
        if (
            approval_token is None
            or approval_registry is None
            or (approval_authority is None and trusted_boundary is None)
            or payload is None
            or not actor
        ):
            raise SecurityError(
                "Write operation requires a signed approval token, trusted boundary/authority, "
                "registry, actor, and payload"
            )
        expected_contract_hash = compute_operation_contract_hash(operation)
        approval_registry.verify_and_consume(
            approval_token,
            operation_id=operation.id,
            payload=payload,
            tenant=tenant,
            filial_code=filial_code,
            environment=environment,
            actor=actor,
            authority=approval_authority,
            trusted_boundary=trusted_boundary,
            api_origin=api_origin,
            project_code=project_code,
            filial_id=filial_id,
            contract_hash=expected_contract_hash if approval_token.contract_hash else None,
            http_method=operation.http_method if project_code is not None else None,
            path=operation.path if project_code is not None else None,
            now=now,
        )
