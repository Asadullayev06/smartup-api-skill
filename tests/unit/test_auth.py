from __future__ import annotations

import base64

import pytest

from smartup.auth import (
    AuthConfigurationError,
    AuthMode,
    inspect_environment,
    load_runtime_config,
)
from smartup.security import SecurityError


def test_proxy_auth_mode_without_username_password() -> None:
    env = {
        "SMARTUP_API_AUTH": "__AGY_SECRET_SMARTUP_API_AUTH__",
        "SMARTUP_BASE_URL": "https://app-api.smartup.online",
        "SMARTUP_FILIAL_ID": "SYN-FILIAL-99",
        "SMARTUP_ENVIRONMENT": "sandbox",
        "SMARTUP_LIVE_TESTS": "1",
        "SMARTUP_ALLOW_WRITES": "false",
        "SMARTUP_TIMEZONE": "Asia/Tashkent",
        "SMARTUP_AUTH_MODE": "proxy",
    }
    cfg = load_runtime_config(env)
    assert cfg.auth_mode == AuthMode.PROXY
    assert cfg.allow_writes is False
    headers = cfg.build_headers(project_code="trade")
    # Proxy placeholder is passed directly, NOT base64-encoded
    assert headers["Authorization"] == "Basic __AGY_SECRET_SMARTUP_API_AUTH__"
    assert headers["filial_id"] == "SYN-FILIAL-99"
    assert "__AGY_SECRET_SMARTUP_API_AUTH__" not in repr(cfg)
    assert "SYN-FILIAL-99" not in repr(cfg)


def test_proxy_auth_preserves_existing_basic_prefix() -> None:
    env = {
        "SMARTUP_API_AUTH": "Basic __PROXY_TOKEN__",
        "SMARTUP_FILIAL_ID": "SYN-F1",
        "SMARTUP_LIVE_TESTS": "1",
        "SMARTUP_AUTH_MODE": "proxy",
    }
    cfg = load_runtime_config(env)
    assert cfg.build_headers(project_code="anor")["Authorization"] == "Basic __PROXY_TOKEN__"


def test_basic_auth_mode_encodes_credentials() -> None:
    env = {
        "SMARTUP_USERNAME": "syn_user",
        "SMARTUP_PASSWORD": "syn_password",
        "SMARTUP_FILIAL_ID": "SYN-F1",
        "SMARTUP_LIVE_TESTS": "1",
        "SMARTUP_AUTH_MODE": "basic",
    }
    cfg = load_runtime_config(env)
    expected = base64.b64encode(b"syn_user:syn_password").decode("ascii")
    assert cfg.build_headers(project_code="trade")["Authorization"] == f"Basic {expected}"


def test_auth_validation_rejects_unsafe_or_missing_config() -> None:
    base_env = {
        "SMARTUP_API_AUTH": "__PROXY_PLACEHOLDER__",
        "SMARTUP_FILIAL_ID": "SYN-F1",
        "SMARTUP_LIVE_TESTS": "1",
        "SMARTUP_AUTH_MODE": "proxy",
    }

    with pytest.raises(AuthConfigurationError):
        load_runtime_config({**base_env, "SMARTUP_LIVE_TESTS": "0"})

    with pytest.raises(SecurityError):
        load_runtime_config({**base_env, "SMARTUP_ALLOW_WRITES": "true"})

    with pytest.raises(SecurityError):
        load_runtime_config({**base_env, "SMARTUP_BASE_URL": "https://api.smartup.online"})

    with pytest.raises(SecurityError):
        load_runtime_config({**base_env, "SMARTUP_ENVIRONMENT": "production"})

    with pytest.raises(AuthConfigurationError):
        load_runtime_config({**base_env, "SMARTUP_API_AUTH": ""})

    with pytest.raises(AuthConfigurationError):
        load_runtime_config({**base_env, "SMARTUP_TIMEZONE": "Invalid/Zone"})


def test_inspect_environment_never_exposes_secret_values() -> None:
    diag = inspect_environment(
        {"SMARTUP_API_AUTH": "super_secret_placeholder", "SMARTUP_FILIAL_ID": "99999"}
    )
    assert diag["has_smartup_api_auth"] is True
    assert diag["has_smartup_filial_id"] is True
    assert "super_secret_placeholder" not in str(diag)
    assert "99999" not in str(diag)
