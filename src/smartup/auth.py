"""Environment and authentication configuration for SmartUp API Phase 0.2+."""

from __future__ import annotations

import base64
import os
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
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
            f"allow_writes={self.allow_writes}, filial_id='<redacted>', auth='<redacted>')"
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


def inspect_environment(env: Mapping[str, str] | None = None) -> dict[str, object]:
    """Return non-sensitive diagnostic status of Phase 0.2 environment variables."""
    source = os.environ if env is None else env
    return {
        "has_smartup_api_auth": bool((source.get("SMARTUP_API_AUTH") or "").strip()),
        "has_smartup_filial_id": bool((source.get("SMARTUP_FILIAL_ID") or "").strip()),
        "base_url": (source.get("SMARTUP_BASE_URL") or "").strip() or None,
        "environment": (source.get("SMARTUP_ENVIRONMENT") or "").strip() or None,
        "auth_mode": (source.get("SMARTUP_AUTH_MODE") or "").strip() or None,
        "live_tests": (source.get("SMARTUP_LIVE_TESTS") or "").strip() or None,
        "allow_writes": (source.get("SMARTUP_ALLOW_WRITES") or "").strip() or None,
        "timezone": (source.get("SMARTUP_TIMEZONE") or "").strip() or None,
        "has_basic_credentials": bool(
            (source.get("SMARTUP_USERNAME") or "").strip()
            and (source.get("SMARTUP_PASSWORD") or "").strip()
        ),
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
        if not placeholder:
            raise AuthConfigurationError(
                "SMARTUP_API_AUTH network secret placeholder is required in proxy mode"
            )
        # Never manually base64-encode an Antigravity proxy placeholder; send as Basic token
        # unless it already carries a Basic scheme prefix.
        if placeholder.lower().startswith("basic "):
            auth_header = placeholder
        else:
            auth_header = f"Basic {placeholder}"
    else:
        username = (source.get("SMARTUP_USERNAME") or "").strip()
        password = (source.get("SMARTUP_PASSWORD") or "").strip()
        if not username or not password:
            raise AuthConfigurationError(
                "SMARTUP_USERNAME and SMARTUP_PASSWORD are required in basic mode"
            )
        encoded = base64.b64encode(f"{username}:{password}".encode()).decode("ascii")
        auth_header = f"Basic {encoded}"

    return SmartUpRuntimeConfig(
        base_url=base_url,
        filial_id=filial_id,
        environment=environment,
        timezone_name=timezone_name,
        auth_mode=auth_mode,
        live_tests_enabled=live_enabled,
        allow_writes=allow_writes,
        _auth_header_value=auth_header,
    )
