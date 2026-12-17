"""Configuration, OrganizationContext, and non-leaking credential providers for SDK."""

from __future__ import annotations

import base64
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol, runtime_checkable
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from smartup.auth import AuthMode
from smartup.sdk.errors import AuthenticationError, ConfigurationError
from smartup.security import DEFAULT_BASE_URL, RETIRED_HOSTS, SecurityError, validate_api_url

MOCK_BASE_URL = "https://mock.smartup.invalid"


class ExecutionMode(StrEnum):
    """SDK execution boundary mode separating offline mocks from future live ops."""

    FIXTURE = "fixture"
    MOCK = "mock"
    DRY_RUN = "dry_run"
    LIVE_DISABLED = "live_disabled"


@dataclass(frozen=True)
class OrganizationContext:
    """Explicit multi-tenant & multi-branch isolation context (distinguishes filial_id/code)."""

    tenant_id: str
    filial_id: str
    filial_code: str | None = None
    allowed_filial_ids: frozenset[str] = field(default_factory=frozenset)
    strict_single_branch: bool = True
    filial_code_map: Mapping[str, str] | tuple[tuple[str, str], ...] = field(
        default_factory=dict
    )

    def __post_init__(self) -> None:
        if not isinstance(self.tenant_id, str) or not self.tenant_id.strip():
            raise ConfigurationError("OrganizationContext.tenant_id is required")
        if not isinstance(self.filial_id, str) or not self.filial_id.strip():
            raise ConfigurationError("OrganizationContext.filial_id is required")
        if self.filial_code is not None and (
            not isinstance(self.filial_code, str) or not self.filial_code.strip()
        ):
            raise ConfigurationError(
                "OrganizationContext.filial_code cannot be empty/whitespace when provided"
            )
        tid = self.tenant_id.strip()
        fid = self.filial_id.strip()
        fcode = self.filial_code.strip() if self.filial_code else None
        allowed = (
            frozenset(x.strip() for x in self.allowed_filial_ids if str(x).strip())
            if self.allowed_filial_ids
            else frozenset({fid})
        )
        if fid not in allowed:
            raise ConfigurationError(
                "OrganizationContext.filial_id must be included in allowed_filial_ids"
            )

        raw_map: dict[str, str] = {}
        raw_items = (
            self.filial_code_map.items()
            if isinstance(self.filial_code_map, Mapping)
            else self.filial_code_map
        )
        seen_codes: dict[str, str] = {}
        for k, v in raw_items:
            k_str = str(k).strip()
            v_str = str(v).strip()
            if not k_str or not v_str:
                raise ConfigurationError(
                    "OrganizationContext.filial_code_map entries must be non-empty strings"
                )
            if k_str not in allowed:
                raise ConfigurationError(
                    "OrganizationContext.filial_code_map keys must belong to allowed_filial_ids"
                )
            if v_str in seen_codes and seen_codes[v_str] != k_str:
                raise ConfigurationError(
                    "Duplicate filial_code mapped to multiple branches in filial_code_map"
                )
            seen_codes[v_str] = k_str
            raw_map[k_str] = v_str

        if fcode is not None:
            if fid in raw_map and raw_map[fid] != fcode:
                raise ConfigurationError(
                    "OrganizationContext.filial_code conflicts with filial_code_map"
                )
            if fcode in seen_codes and seen_codes[fcode] != fid:
                raise ConfigurationError(
                    "OrganizationContext.filial_code collides with another branch mapping"
                )
            raw_map[fid] = fcode

        frozen_pairs = tuple(sorted(raw_map.items()))
        object.__setattr__(self, "tenant_id", tid)
        object.__setattr__(self, "filial_id", fid)
        object.__setattr__(self, "filial_code", fcode)
        object.__setattr__(self, "allowed_filial_ids", allowed)
        object.__setattr__(self, "filial_code_map", frozen_pairs)

    def filial_codes_by_id(self) -> dict[str, str]:
        """Return explicit authorized filial_id -> filial_code mapping."""
        if isinstance(self.filial_code_map, Mapping):
            return dict(self.filial_code_map)
        return dict(self.filial_code_map)

    def expected_code_for(self, filial_id: str) -> str | None:
        """Return explicitly bound filial_code for a filial_id, if configured."""
        return self.filial_codes_by_id().get(filial_id)

    def filial_id_for_code(self, filial_code: str) -> str | None:
        """Resolve an explicitly mapped filial_id from filial_code (never implicit equality)."""
        for fid, code in self.filial_codes_by_id().items():
            if code == filial_code:
                return fid
        return None

    def __repr__(self) -> str:
        return (
            "OrganizationContext(tenant_id='<redacted>', filial_id='<redacted>', "
            f"has_filial_code={self.filial_code is not None}, "
            f"allowed_branch_count={len(self.allowed_filial_ids)}, "
            f"code_mapping_count={len(self.filial_codes_by_id())}, "
            f"strict_single_branch={self.strict_single_branch})"
        )


@runtime_checkable
class CredentialProvider(Protocol):
    """Unified credential-resolution protocol bound to a single validated API origin."""

    @property
    def auth_mode_label(self) -> str:
        """Sanitized identifier describing auth mechanism."""
        ...

    @property
    def is_live_credential(self) -> bool:
        """True if holding real or proxy-swapped live credentials (blocked in Phase 2)."""
        ...

    def get_authorization_header(self, api_origin: str) -> str:
        """Resolve Authorization header only when api_origin matches bound origin."""
        ...


def _normalize_origin(url: str) -> str:
    parsed = urlsplit(url.strip())
    return f"{parsed.scheme.lower()}://{(parsed.hostname or '').lower()}"


@dataclass(frozen=True)
class MockCredentialProvider:
    """Explicit offline mock auth provider; never reads live secrets from environment."""

    bound_origin: str = DEFAULT_BASE_URL
    token_label: str = "Basic [MOCK_TRANSPORT_ONLY]"  # noqa: S105

    @property
    def auth_mode_label(self) -> str:
        return "mock_transport"

    @property
    def is_live_credential(self) -> bool:
        return False

    def get_authorization_header(self, api_origin: str) -> str:
        if _normalize_origin(api_origin) != _normalize_origin(self.bound_origin):
            raise AuthenticationError(
                "Mock credentials cannot cross API origins",
                error_classification="credential_origin_mismatch",
            )
        return self.token_label

    def __repr__(self) -> str:
        return f"MockCredentialProvider(bound_origin={self.bound_origin!r})"


@dataclass(frozen=True)
class BasicAuthProvider:
    """Standard HTTP Basic Auth preserving password whitespace verbatim."""

    _username: str
    _password: str
    bound_origin: str = DEFAULT_BASE_URL

    def __post_init__(self) -> None:
        validate_api_url(self.bound_origin)
        if not isinstance(self._username, str) or not self._username.strip():
            raise AuthenticationError("BasicAuthProvider requires non-empty username")
        if not isinstance(self._password, str) or self._password == "":
            raise AuthenticationError("BasicAuthProvider requires non-empty password")
        if any(c in s for s in (self._username, self._password) for c in ("\r", "\n")):
            raise AuthenticationError("CR/LF characters are forbidden in Basic credentials")

    @property
    def auth_mode_label(self) -> str:
        return "basic"

    @property
    def is_live_credential(self) -> bool:
        return True

    def get_authorization_header(self, api_origin: str) -> str:
        if _normalize_origin(api_origin) != _normalize_origin(self.bound_origin):
            raise AuthenticationError(
                "Credentials cannot cross API origins",
                error_classification="credential_origin_mismatch",
            )
        raw = f"{self._username}:{self._password}".encode()
        return "Basic " + base64.b64encode(raw).decode("ascii")

    def __repr__(self) -> str:
        return (
            f"BasicAuthProvider(bound_origin={self.bound_origin!r}, "
            "username='<redacted>', password='<redacted>')"
        )


@dataclass(frozen=True)
class AntigravityProxyAuthProvider:
    """Antigravity proxy-swapped Basic Auth provider bound to canonical host."""

    _proxy_secret_placeholder: str
    _proxy_username: str | None = None
    bound_origin: str = DEFAULT_BASE_URL

    def __post_init__(self) -> None:
        validate_api_url(self.bound_origin)
        sec = (self._proxy_secret_placeholder or "").strip()
        if not sec or "\r" in sec or "\n" in sec:
            raise AuthenticationError("Valid proxy secret placeholder is required")
        user = (self._proxy_username or "").strip()
        if user and sec.lower().startswith("basic "):
            raise AuthenticationError(
                "Ambiguous proxy auth: Basic prefix cannot combine with proxy username"
            )
        if not user and not sec.lower().startswith("basic "):
            raise AuthenticationError(
                "Proxy username is required when SMARTUP_API_AUTH lacks 'Basic ' prefix"
            )

    @property
    def auth_mode_label(self) -> str:
        return "proxy"

    @property
    def is_live_credential(self) -> bool:
        return True

    def get_authorization_header(self, api_origin: str) -> str:
        if _normalize_origin(api_origin) != _normalize_origin(self.bound_origin):
            raise AuthenticationError(
                "Proxy credentials cannot cross API origins",
                error_classification="credential_origin_mismatch",
            )
        sec = self._proxy_secret_placeholder.strip()
        user = (self._proxy_username or "").strip()
        if user:
            encoded = base64.b64encode(f"{user}:{sec}".encode()).decode("ascii")
            return f"Basic {encoded}"
        return sec

    def __repr__(self) -> str:
        return (
            f"AntigravityProxyAuthProvider(bound_origin={self.bound_origin!r}, "
            "username='<redacted>', secret='<redacted>')"
        )


def resolve_credential_provider_from_env(
    env: Mapping[str, str] | None = None,
    *,
    base_url: str = DEFAULT_BASE_URL,
) -> CredentialProvider:
    """Resolve live Basic or Proxy CredentialProvider without silent fallback."""
    source = os.environ if env is None else env
    raw_mode = (source.get("SMARTUP_AUTH_MODE") or "proxy").strip().lower()
    try:
        mode = AuthMode(raw_mode)
    except ValueError as exc:
        raise ConfigurationError(f"Unsupported SMARTUP_AUTH_MODE: {raw_mode!r}") from exc

    if mode == AuthMode.PROXY:
        return AntigravityProxyAuthProvider(
            _proxy_secret_placeholder=(source.get("SMARTUP_API_AUTH") or ""),
            _proxy_username=(source.get("SMARTUP_API_AUTH_USERNAME") or ""),
            bound_origin=base_url,
        )
    return BasicAuthProvider(
        _username=(source.get("SMARTUP_USERNAME") or "").strip(),
        _password=(source.get("SMARTUP_PASSWORD") or ""),
        bound_origin=base_url,
    )


def validate_sdk_base_url(base_url: str, *, allow_mock_origin: bool) -> str:
    """Validate HTTPS canonical SmartUp host (or synthetic mock origin when mock-only)."""
    if not isinstance(base_url, str) or not base_url.strip():
        raise ConfigurationError("base_url must be a non-empty HTTPS URL")
    cleaned = base_url.strip().rstrip("/")
    parsed = urlsplit(cleaned)
    hostname = (parsed.hostname or "").lower()
    if hostname in RETIRED_HOSTS:
        raise ConfigurationError(
            f"Retired legacy host '{hostname}' blocked (cutoff 2026-12-19); "
            f"use '{DEFAULT_BASE_URL}'"
        )
    if allow_mock_origin and cleaned == MOCK_BASE_URL:
        return cleaned
    try:
        return validate_api_url(cleaned).rstrip("/")
    except SecurityError as exc:
        raise ConfigurationError(str(exc)) from exc


@dataclass(frozen=True)
class SmartUpConfig:
    """Validated SDK configuration preserving live-execution & write safety guards."""

    organization: OrganizationContext
    base_url: str = DEFAULT_BASE_URL
    environment: str = "offline-mock"
    timezone_name: str = "Asia/Tashkent"
    execution_mode: ExecutionMode = ExecutionMode.MOCK
    allow_live_network: bool = False
    allow_writes: bool = False
    write_transport_enabled: bool = False
    timeout_seconds: float = 20.0
    max_response_bytes: int = 10_000_000
    max_retries: int = 2
    quota_floor: int = 0
    require_known_quota: bool = False
    max_requests: int = 100
    proxy_url: str | None = None
    credential_provider: CredentialProvider | None = None

    def __post_init__(self) -> None:
        is_mock_mode = self.execution_mode in (
            ExecutionMode.MOCK,
            ExecutionMode.FIXTURE,
            ExecutionMode.DRY_RUN,
        )
        if is_mock_mode and self.allow_live_network:
            raise ConfigurationError(
                "allow_live_network=True is forbidden when "
                f"execution_mode={self.execution_mode.value!r}"
            )
        normalized_url = validate_sdk_base_url(
            self.base_url, allow_mock_origin=is_mock_mode and not self.allow_live_network
        )
        object.__setattr__(self, "base_url", normalized_url)

        if self.environment not in ("offline-mock", "sandbox", "production"):
            raise ConfigurationError(
                f"Invalid environment {self.environment!r}; "
                "expected offline-mock/sandbox/production"
            )
        try:
            ZoneInfo(self.timezone_name)
        except ZoneInfoNotFoundError as exc:
            raise ConfigurationError(f"Invalid timezone_name: {self.timezone_name!r}") from exc

        if self.timeout_seconds <= 0:
            raise ConfigurationError("timeout_seconds must be > 0")
        if self.max_response_bytes <= 0:
            raise ConfigurationError("max_response_bytes must be > 0")
        if self.max_retries < 0 or self.max_retries > 5:
            raise ConfigurationError("max_retries must be between 0 and 5")
        if self.quota_floor < 0:
            raise ConfigurationError("quota_floor must be >= 0")
        if self.max_requests <= 0:
            raise ConfigurationError("max_requests must be >= 1")
        if self.proxy_url is not None:
            if not self.allow_live_network or is_mock_mode:
                raise ConfigurationError(
                    "proxy_url is forbidden in offline/mock/dry-run execution modes"
                )
            parsed_proxy = urlsplit(self.proxy_url.strip())
            if parsed_proxy.scheme not in ("http", "https") or not parsed_proxy.netloc:
                raise ConfigurationError("Invalid proxy_url")
            if parsed_proxy.username or parsed_proxy.password:
                raise ConfigurationError("Embedded credentials in proxy_url are forbidden")

        if self.credential_provider is None:
            object.__setattr__(
                self,
                "credential_provider",
                MockCredentialProvider(bound_origin=self.base_url),
            )

    @classmethod
    def for_mock(
        cls,
        *,
        tenant_id: str = "synth_tenant",
        filial_id: str = "SYNTH_FILIAL_001",
        filial_code: str | None = None,
        allowed_filial_ids: set[str] | frozenset[str] | None = None,
        strict_single_branch: bool = True,
        filial_code_map: Mapping[str, str] | None = None,
        base_url: str = DEFAULT_BASE_URL,
        timezone_name: str = "Asia/Tashkent",
        max_requests: int = 100,
        quota_floor: int = 0,
        require_known_quota: bool = False,
        max_retries: int = 2,
        max_response_bytes: int = 10_000_000,
    ) -> SmartUpConfig:
        """Construct an explicit offline mock SDK configuration (never reads env secrets)."""
        org = OrganizationContext(
            tenant_id=tenant_id,
            filial_id=filial_id,
            filial_code=filial_code,
            allowed_filial_ids=frozenset(allowed_filial_ids or ()),
            strict_single_branch=strict_single_branch,
            filial_code_map=dict(filial_code_map or {}),
        )
        return cls(
            organization=org,
            base_url=base_url,
            environment="offline-mock",
            timezone_name=timezone_name,
            execution_mode=ExecutionMode.MOCK,
            allow_live_network=False,
            allow_writes=False,
            write_transport_enabled=False,
            max_requests=max_requests,
            quota_floor=quota_floor,
            require_known_quota=require_known_quota,
            max_retries=max_retries,
            max_response_bytes=max_response_bytes,
            credential_provider=MockCredentialProvider(bound_origin=base_url),
        )

    def __repr__(self) -> str:
        return (
            f"SmartUpConfig(base_url={self.base_url!r}, environment={self.environment!r}, "
            f"execution_mode={self.execution_mode.value!r}, "
            f"allow_live_network={self.allow_live_network}, "
            f"allow_writes={self.allow_writes}, "
            f"organization={self.organization!r}, "
            f"credential_provider={self.credential_provider!r})"
        )
