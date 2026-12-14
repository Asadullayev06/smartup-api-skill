"""Environment and authentication configuration for SmartUp API Phase 0.2+."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from smartup.security import DEFAULT_BASE_URL, SecurityError, validate_api_url


class AuthMode(StrEnum):
    """Supported credential injection modes."""

    PROXY = "proxy"
    BASIC = "basic"


class AuthConfigurationError(ValueError):
    """Raised when required environment configuration is missing or invalid."""


@dataclass(frozen=True)
class SmartUpRuntimeConfig:
    """Validated, non-leaking runtime configuration for bounded read-only verification."""

    base_url: str
    filial_id: str
    environment: str
    timezone_name: str
    auth_mode: AuthMode
    live_tests_enabled: bool
    allow_writes: bool
    _auth_header_value: str
    filial_code: str | None = None

    def __post_init__(self) -> None:
        """Enforce safety and configuration invariants even on direct construction (F16)."""
        validate_api_url(self.base_url)
        if not isinstance(self.filial_id, str) or not self.filial_id.strip():
            raise AuthConfigurationError("SMARTUP_FILIAL_ID is required for explicit org isolation")
        if self.environment != "sandbox":
            raise SecurityError(
                f"SMARTUP_ENVIRONMENT must be 'sandbox' for verification (got {self.environment!r})"
            )
        try:
            ZoneInfo(self.timezone_name)
        except ZoneInfoNotFoundError as exc:
            raise AuthConfigurationError(
                f"Invalid SMARTUP_TIMEZONE: {self.timezone_name!r}"
            ) from exc
        if self.allow_writes:
            raise SecurityError("SMARTUP_ALLOW_WRITES must be false in Phase 0.2 read-only harness")
        if not isinstance(self.auth_mode, AuthMode):
            raise AuthConfigurationError(f"Unsupported AuthMode: {self.auth_mode!r}")
        if (
            not isinstance(self._auth_header_value, str)
            or not self._auth_header_value.strip()
            or "\r" in self._auth_header_value
            or "\n" in self._auth_header_value
        ):
            raise AuthConfigurationError("Valid non-empty Authorization header value is required")
        if self.filial_code is not None and not self.filial_code.strip():
            raise AuthConfigurationError("filial_code cannot be whitespace-only when specified")

    def assert_live_verification_allowed(self) -> None:
        """Re-verify live opt-in and safety invariants before executing verification (F16)."""
        validate_api_url(self.base_url)
        if self.allow_writes:
            raise SecurityError("Read verification cannot run when allow_writes=True")
        if self.environment != "sandbox":
            raise SecurityError("Read verification is restricted to sandbox environment")
        if not self.live_tests_enabled:
            raise AuthConfigurationError(
                "live_tests_enabled=True (SMARTUP_LIVE_TESTS=1) is required to run verification"
            )

    def build_headers(
        self,
        *,
        project_code: str,
        extra_headers: Mapping[str, str] | None = None,
    ) -> dict[str, str]:
        """Construct request headers including Authorization without exposing secrets in repr."""
        headers: dict[str, str] = {
            "Authorization": self._auth_header_value,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "project_code": project_code,
            "filial_id": self.filial_id,
        }
        if extra_headers:
            for k, v in extra_headers.items():
                if k.lower() == "authorization":
                    raise SecurityError("Overriding Authorization header is forbidden")
                headers[k] = v
        return headers

    def __repr__(self) -> str:
        return (
            f"SmartUpRuntimeConfig(base_url={self.base_url!r}, "
            f"environment={self.environment!r}, timezone={self.timezone_name!r}, "
            f"auth_mode={self.auth_mode.value!r}, live_tests_enabled={self.live_tests_enabled}, "
            f"allow_writes={self.allow_writes}, filial_id='<redacted>', "
            f"filial_code='<redacted>', auth='<redacted>')"
        )


def _parse_bool(raw: str | None, *, default: bool = False) -> bool:
    if raw is None or not raw.strip():
        return default
    norm = raw.strip().lower()
    if norm in ("1", "true", "yes", "on"):
        return True
    if norm in ("0", "false", "no", "off"):
        return False
    raise AuthConfigurationError(f"Invalid boolean setting: {raw!r}")


def _sanitize_diagnostic_url(raw: str | None) -> str | None:
    if raw is None or not raw.strip():
        return None
    try:
        validated = validate_api_url(raw)
    except SecurityError:
        return "<redacted_invalid_or_disallowed_url>"
    parsed = urlsplit(validated)
    host = parsed.hostname or ""
    port_suffix = f":{parsed.port}" if parsed.port else ""
    path = parsed.path or ""
    return f"{parsed.scheme}://{host}{port_suffix}{path}"


def inspect_environment(env: Mapping[str, str] | None = None) -> dict[str, object]:
    """Return non-sensitive diagnostic status of Phase 0.2 environment variables."""
    source = os.environ if env is None else env
    has_proxy_secret = bool((source.get("SMARTUP_API_AUTH") or "").strip())
    has_proxy_user = bool((source.get("SMARTUP_API_AUTH_USERNAME") or "").strip())
    has_raw_basic = bool(
        (source.get("SMARTUP_USERNAME") or "").strip()
        and (source.get("SMARTUP_PASSWORD") or "")
    )
    return {
        "has_smartup_api_auth": has_proxy_secret,
        "has_smartup_api_auth_username": has_proxy_user,
        "has_smartup_filial_id": bool((source.get("SMARTUP_FILIAL_ID") or "").strip()),
        "has_smartup_filial_code": bool((source.get("SMARTUP_FILIAL_CODE") or "").strip()),
        "base_url": _sanitize_diagnostic_url(source.get("SMARTUP_BASE_URL")),
        "environment": (source.get("SMARTUP_ENVIRONMENT") or "").strip() or None,
        "auth_mode": (source.get("SMARTUP_AUTH_MODE") or "").strip() or None,
        "live_tests": (source.get("SMARTUP_LIVE_TESTS") or "").strip() or None,
        "allow_writes": (source.get("SMARTUP_ALLOW_WRITES") or "").strip() or None,
        "timezone": (source.get("SMARTUP_TIMEZONE") or "").strip() or None,
        "has_basic_credentials": has_raw_basic or (has_proxy_secret and has_proxy_user),
    }


def load_runtime_config(
    env: Mapping[str, str] | None = None,
    *,
    require_live_opt_in: bool = True,
) -> SmartUpRuntimeConfig:
    """Load and strictly validate environment variables for read-only SmartUp verification."""
    source = os.environ if env is None else env

    live_enabled = _parse_bool(source.get("SMARTUP_LIVE_TESTS"), default=False)
    if require_live_opt_in and not live_enabled:
        raise AuthConfigurationError(
            "SMARTUP_LIVE_TESTS=1 is required to enable live read-only verification"
        )

    allow_writes = _parse_bool(source.get("SMARTUP_ALLOW_WRITES"), default=False)
    if allow_writes:
        raise SecurityError("SMARTUP_ALLOW_WRITES must be false in Phase 0.2 read-only harness")

    raw_base_url = (source.get("SMARTUP_BASE_URL") or DEFAULT_BASE_URL).strip()
    base_url = validate_api_url(raw_base_url)

    filial_id = (source.get("SMARTUP_FILIAL_ID") or "").strip()
    if not filial_id:
        raise AuthConfigurationError("SMARTUP_FILIAL_ID is required for explicit org isolation")
    filial_code = (source.get("SMARTUP_FILIAL_CODE") or "").strip() or None

    environment = (source.get("SMARTUP_ENVIRONMENT") or "sandbox").strip().lower()
    if environment != "sandbox":
        raise SecurityError(
            f"SMARTUP_ENVIRONMENT must be 'sandbox' for verification (got {environment!r})"
        )

    timezone_name = (source.get("SMARTUP_TIMEZONE") or "Asia/Tashkent").strip()
    try:
        ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError as exc:
        raise AuthConfigurationError(f"Invalid SMARTUP_TIMEZONE: {timezone_name!r}") from exc

    raw_mode = (source.get("SMARTUP_AUTH_MODE") or "proxy").strip().lower()
    try:
        auth_mode = AuthMode(raw_mode)
    except ValueError as exc:
        raise AuthConfigurationError(f"Unsupported SMARTUP_AUTH_MODE: {raw_mode!r}") from exc

    if auth_mode == AuthMode.PROXY:
        placeholder = (source.get("SMARTUP_API_AUTH") or "").strip()
        proxy_username = (source.get("SMARTUP_API_AUTH_USERNAME") or "").strip()
        if not placeholder:
            raise AuthConfigurationError(
                "SMARTUP_API_AUTH network secret placeholder is required in proxy mode"
            )
        if proxy_username:
            if placeholder.lower().startswith("basic "):
                raise AuthConfigurationError(
                    "Ambiguous proxy auth: SMARTUP_API_AUTH already has a Basic prefix "
                    "while SMARTUP_API_AUTH_USERNAME is set"
                )
            # Antigravity Basic Auth network secret: username in SMARTUP_API_AUTH_USERNAME,
            # proxy-swapped secret placeholder in SMARTUP_API_AUTH -> standard Basic encoding.
            encoded = base64.b64encode(f"{proxy_username}:{placeholder}".encode()).decode("ascii")
            auth_header = f"Basic {encoded}"
        elif placeholder.lower().startswith("basic "):
            auth_header = placeholder
        else:
            raise AuthConfigurationError(
                "SMARTUP_API_AUTH_USERNAME is required in proxy mode when SMARTUP_API_AUTH "
                "is not a pre-formatted 'Basic <token>' value"
            )
    else:
        username = (source.get("SMARTUP_USERNAME") or "").strip()
        raw_password = source.get("SMARTUP_PASSWORD")
        password = raw_password if raw_password is not None else ""
        if not username or not password:
            raise AuthConfigurationError(
                "SMARTUP_USERNAME and SMARTUP_PASSWORD are required in basic mode"
            )
        encoded = base64.b64encode(f"{username}:{password}".encode()).decode("ascii")
        auth_header = f"Basic {encoded}"

    return SmartUpRuntimeConfig(
        base_url=base_url,
        filial_id=filial_id,
        filial_code=filial_code,
        environment=environment,
        timezone_name=timezone_name,
        auth_mode=auth_mode,
        live_tests_enabled=live_enabled,
        allow_writes=allow_writes,
        _auth_header_value=auth_header,
    )


@runtime_checkable
class SharedIncidentStateStore(Protocol):
    """Portable interface for cross-environment org-scope incident state coordination (F32)."""

    def load_incident(self) -> dict[str, Any] | None:
        """Return active or cleared incident state if recorded, else None."""
        ...

    def assert_not_suspended(self) -> None:
        """Raise SecurityError/OrgScopeSuspensionError if suspension is active or unknown."""
        ...

    def record_incident(self, incident: dict[str, Any]) -> dict[str, Any]:
        """Persist a sanitized fail-closed suspension marker."""
        ...

    def clear_incident(self, cleared: dict[str, Any]) -> dict[str, Any]:
        """Record an authorized clearance transition after operator review."""
        ...


@dataclass(frozen=True)
class LiveVerificationAuthorization:
    """Short-lived signed operator clearance binding environment, origin, and org scope (F32)."""

    authorization_id: str
    environment: str
    api_origin: str
    filial_id: str
    operator_id: str
    isolation_confirmed: bool
    issued_at: datetime
    expires_at: datetime
    issuer: str
    nonce: str
    signature: str
    incident_cleared_id: str | None = None


def _canonical_live_auth_bytes(auth: LiveVerificationAuthorization) -> bytes:
    if auth.issued_at.tzinfo is None or auth.expires_at.tzinfo is None:
        raise SecurityError("LiveVerificationAuthorization timestamps must be timezone-aware")
    material = {
        "authorization_id": auth.authorization_id,
        "nonce": auth.nonce,
        "environment": auth.environment,
        "api_origin": auth.api_origin.rstrip("/"),
        "filial_id": auth.filial_id,
        "operator_id": auth.operator_id,
        "isolation_confirmed": auth.isolation_confirmed,
        "issued_at": auth.issued_at.astimezone(UTC).isoformat(),
        "expires_at": auth.expires_at.astimezone(UTC).isoformat(),
        "issuer": auth.issuer,
        "incident_cleared_id": auth.incident_cleared_id or "",
    }
    return json.dumps(material, sort_keys=True, separators=(",", ":")).encode("utf-8")


@dataclass(frozen=True)
class LiveAuthorizationBoundary:
    """Trusted application-layer boundary for cross-environment live read authorization (F32)."""

    issuer_id: str
    _signing_key: bytes
    authorized_operators: frozenset[str]
    revoked_auth_ids: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        if not self.issuer_id.strip():
            raise SecurityError("LiveAuthorizationBoundary issuer_id must be non-empty")
        if not isinstance(self._signing_key, bytes) or len(self._signing_key) < 16:
            raise SecurityError("LiveAuthorizationBoundary signing key must be at least 16 bytes")
        if not self.authorized_operators:
            raise SecurityError(
                "LiveAuthorizationBoundary requires non-empty authorized_operators"
            )

    def __repr__(self) -> str:
        return (
            f"LiveAuthorizationBoundary(issuer_id={self.issuer_id!r}, "
            "signing_key='<redacted>')"
        )

    @classmethod
    def from_bootstrap_secret(
        cls,
        *,
        issuer_id: str,
        signing_key: bytes,
        authorized_operators: set[str] | frozenset[str],
    ) -> LiveAuthorizationBoundary:
        """Construct trusted live authorization boundary outside agent control."""
        ops = frozenset(o.strip() for o in authorized_operators if o.strip())
        return cls(issuer_id=issuer_id.strip(), _signing_key=signing_key, authorized_operators=ops)

    def revoke_authorization(self, authorization_id: str) -> None:
        """Revoke a live verification authorization token so future checks fail closed."""
        if not authorization_id.strip():
            raise SecurityError("authorization_id is required to revoke live authorization")
        self.revoked_auth_ids.add(authorization_id.strip())

    def issue_authorization(
        self,
        *,
        authorization_id: str,
        nonce: str,
        operator_id: str,
        environment: str,
        api_origin: str,
        filial_id: str,
        isolation_confirmed: bool,
        incident_cleared_id: str | None = None,
        ttl_seconds: int = 900,
        now: datetime | None = None,
    ) -> LiveVerificationAuthorization:
        """Mint a signed, bound live read verification authorization token."""
        if isolation_confirmed is not True:
            raise SecurityError(
                "Explicit isolation_confirmed=True is required to authorize live checks"
            )
        op = operator_id.strip()
        if not op or op not in self.authorized_operators:
            raise SecurityError("Operator is not authorized in LiveAuthorizationBoundary")
        if environment != "sandbox":
            raise SecurityError(
                f"Live read authorization restricted to sandbox (got {environment!r})"
            )
        validated_origin = validate_api_url(api_origin).rstrip("/")
        if not filial_id.strip():
            raise SecurityError("Explicit filial_id binding is required for live authorization")
        if not authorization_id.strip() or not nonce.strip():
            raise SecurityError("Non-empty authorization_id and nonce are required")
        if ttl_seconds <= 0 or ttl_seconds > 3600:
            raise SecurityError("Live authorization TTL must be between 1 and 3600 seconds")

        issued = (now or datetime.now(UTC)).astimezone(UTC)
        expires = issued + timedelta(seconds=ttl_seconds)
        unsigned = LiveVerificationAuthorization(
            authorization_id=authorization_id.strip(),
            environment=environment,
            api_origin=validated_origin,
            filial_id=filial_id.strip(),
            operator_id=op,
            isolation_confirmed=True,
            issued_at=issued,
            expires_at=expires,
            issuer=self.issuer_id,
            nonce=nonce.strip(),
            signature="",
            incident_cleared_id=incident_cleared_id,
        )
        sig = hmac.new(
            self._signing_key,
            _canonical_live_auth_bytes(unsigned),
            hashlib.sha256,
        ).hexdigest()
        return LiveVerificationAuthorization(
            authorization_id=unsigned.authorization_id,
            environment=unsigned.environment,
            api_origin=unsigned.api_origin,
            filial_id=unsigned.filial_id,
            operator_id=unsigned.operator_id,
            isolation_confirmed=True,
            issued_at=unsigned.issued_at,
            expires_at=unsigned.expires_at,
            issuer=unsigned.issuer,
            nonce=unsigned.nonce,
            signature=sig,
            incident_cleared_id=unsigned.incident_cleared_id,
        )

    def verify_authorization(
        self,
        auth: LiveVerificationAuthorization,
        *,
        environment: str,
        api_origin: str,
        filial_id: str,
        now: datetime | None = None,
    ) -> None:
        """Fail closed unless signature, issuer, operator, expiry, revocation, and scope match."""
        if auth.issuer != self.issuer_id:
            raise SecurityError("Live verification authorization issuer mismatch")
        if not auth.signature:
            raise SecurityError("Live verification authorization missing signature")
        expected = hmac.new(
            self._signing_key,
            _canonical_live_auth_bytes(auth),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(expected, auth.signature):
            raise SecurityError("Live verification authorization signature invalid")
        if auth.authorization_id in self.revoked_auth_ids:
            raise SecurityError("Live verification authorization has been revoked")
        if auth.isolation_confirmed is not True:
            raise SecurityError("Live verification authorization lacks isolation confirmation")
        if auth.operator_id not in self.authorized_operators:
            raise SecurityError("Live verification operator is not authorized")
        if auth.environment != environment:
            raise SecurityError("Live verification authorization environment mismatch")
        if auth.api_origin.rstrip("/") != validate_api_url(api_origin).rstrip("/"):
            raise SecurityError("Live verification authorization API origin mismatch")
        if auth.filial_id != filial_id.strip():
            raise SecurityError("Live verification authorization organization scope mismatch")
        current = (now or datetime.now(UTC)).astimezone(UTC)
        if current < auth.issued_at or current >= auth.expires_at:
            raise SecurityError("Live verification authorization expired or not yet valid")

