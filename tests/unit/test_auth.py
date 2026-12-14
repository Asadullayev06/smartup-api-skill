from __future__ import annotations

import base64

import pytest

from smartup.auth import (
    AuthConfigurationError,
    AuthMode,
    SmartUpRuntimeConfig,
    inspect_environment,
    load_runtime_config,
)
from smartup.security import SecurityError


def test_proxy_auth_mode_with_username_and_secret_f20() -> None:
    env = {
        "SMARTUP_API_AUTH": "__AGY_SECRET_SMARTUP_API_AUTH__",
        "SMARTUP_API_AUTH_USERNAME": "syn_proxy_user@syn_org",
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
    expected = base64.b64encode(
        b"syn_proxy_user@syn_org:__AGY_SECRET_SMARTUP_API_AUTH__"
    ).decode("ascii")
    assert headers["Authorization"] == f"Basic {expected}"
    assert headers["filial_id"] == "SYN-FILIAL-99"
    assert "__AGY_SECRET_SMARTUP_API_AUTH__" not in repr(cfg)
    assert "syn_proxy_user" not in repr(cfg)
    assert "SYN-FILIAL-99" not in repr(cfg)


def test_proxy_auth_preserves_existing_basic_prefix_when_no_username() -> None:
    env = {
        "SMARTUP_API_AUTH": "Basic __PROXY_TOKEN__",
        "SMARTUP_FILIAL_ID": "SYN-F1",
        "SMARTUP_LIVE_TESTS": "1",
        "SMARTUP_AUTH_MODE": "proxy",
    }
    cfg = load_runtime_config(env)
    assert cfg.build_headers(project_code="anor")["Authorization"] == "Basic __PROXY_TOKEN__"


def test_proxy_auth_rejects_unencoded_secret_without_username() -> None:
    env = {
        "SMARTUP_API_AUTH": "__RAW_PASSWORD_PLACEHOLDER__",
        "SMARTUP_FILIAL_ID": "SYN-F1",
        "SMARTUP_LIVE_TESTS": "1",
        "SMARTUP_AUTH_MODE": "proxy",
    }
    with pytest.raises(AuthConfigurationError, match="SMARTUP_API_AUTH_USERNAME"):
        load_runtime_config(env)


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
        "SMARTUP_API_AUTH_USERNAME": "syn_user",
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


def test_direct_runtime_config_construction_cannot_bypass_guards_f16() -> None:
    with pytest.raises(SecurityError):
        SmartUpRuntimeConfig(
            base_url="https://api.smartup.online",
            filial_id="SYN-1",
            environment="sandbox",
            timezone_name="Asia/Tashkent",
            auth_mode=AuthMode.PROXY,
            live_tests_enabled=True,
            allow_writes=False,
            _auth_header_value="Basic tok",
        )
    with pytest.raises(SecurityError):
        SmartUpRuntimeConfig(
            base_url="https://app-api.smartup.online",
            filial_id="SYN-1",
            environment="production",
            timezone_name="Asia/Tashkent",
            auth_mode=AuthMode.PROXY,
            live_tests_enabled=True,
            allow_writes=False,
            _auth_header_value="Basic tok",
        )
    with pytest.raises(SecurityError):
        SmartUpRuntimeConfig(
            base_url="https://app-api.smartup.online",
            filial_id="SYN-1",
            environment="sandbox",
            timezone_name="Asia/Tashkent",
            auth_mode=AuthMode.PROXY,
            live_tests_enabled=True,
            allow_writes=True,
            _auth_header_value="Basic tok",
        )
    with pytest.raises(AuthConfigurationError):
        SmartUpRuntimeConfig(
            base_url="https://app-api.smartup.online",
            filial_id="",
            environment="sandbox",
            timezone_name="Asia/Tashkent",
            auth_mode=AuthMode.PROXY,
            live_tests_enabled=True,
            allow_writes=False,
            _auth_header_value="Basic tok",
        )


def test_inspect_environment_never_exposes_secret_values() -> None:
    diag = inspect_environment(
        {
            "SMARTUP_API_AUTH": "super_secret_placeholder",
            "SMARTUP_API_AUTH_USERNAME": "syn_secret_user",
            "SMARTUP_FILIAL_ID": "99999",
            "SMARTUP_FILIAL_CODE": "SYN-CODE-77",
        }
    )
    assert diag["has_smartup_api_auth"] is True
    assert diag["has_smartup_api_auth_username"] is True
    assert diag["has_smartup_filial_id"] is True
    assert diag["has_smartup_filial_code"] is True
    assert diag["has_basic_credentials"] is True
    assert "super_secret_placeholder" not in str(diag)
    assert "syn_secret_user" not in str(diag)
    assert "99999" not in str(diag)
    assert "SYN-CODE-77" not in str(diag)


def test_inspect_environment_sanitizes_diagnostic_url_pr1_t0() -> None:
    diag = inspect_environment(
        {
            "SMARTUP_BASE_URL": "https://syn_user:syn_pass@app-api.smartup.online/b/x?token=sec",
        }
    )
    assert diag["base_url"] == "<redacted_invalid_or_disallowed_url>"
    assert "syn_user" not in str(diag)
    assert "syn_pass" not in str(diag)
    assert "token=sec" not in str(diag)

    ok_diag = inspect_environment({"SMARTUP_BASE_URL": "https://app-api.smartup.online"})
    assert ok_diag["base_url"] == "https://app-api.smartup.online"


def test_basic_auth_preserves_password_whitespace_pr1_t1() -> None:
    env = {
        "SMARTUP_USERNAME": "syn_user",
        "SMARTUP_PASSWORD": " syn_password ",
        "SMARTUP_FILIAL_ID": "SYN-F1",
        "SMARTUP_LIVE_TESTS": "1",
        "SMARTUP_AUTH_MODE": "basic",
    }
    cfg = load_runtime_config(env)
    expected = base64.b64encode(b"syn_user: syn_password ").decode("ascii")
    assert cfg.build_headers(project_code="trade")["Authorization"] == f"Basic {expected}"


def test_live_authorization_boundary_enforces_scope_expiry_and_revocation_f32() -> None:
    from datetime import UTC, datetime, timedelta

    from smartup.auth import LiveAuthorizationBoundary

    now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    boundary = LiveAuthorizationBoundary.from_bootstrap_secret(
        issuer_id="ops-auth-boundary",
        signing_key=b"live-boundary-secret-32-bytes!!",
        authorized_operators={"admin-sec"},
    )
    with pytest.raises(SecurityError, match="not authorized"):
        boundary.issue_authorization(
            authorization_id="auth-0",
            nonce="n-0",
            operator_id="arbitrary-agent",
            environment="sandbox",
            api_origin="https://app-api.smartup.online",
            filial_id="101",
            isolation_confirmed=True,
            now=now,
        )
    with pytest.raises(SecurityError, match="isolation_confirmed"):
        boundary.issue_authorization(
            authorization_id="auth-0",
            nonce="n-0",
            operator_id="admin-sec",
            environment="sandbox",
            api_origin="https://app-api.smartup.online",
            filial_id="101",
            isolation_confirmed=False,
            now=now,
        )

    auth = boundary.issue_authorization(
        authorization_id="auth-1",
        nonce="n-1",
        operator_id="admin-sec",
        environment="sandbox",
        api_origin="https://app-api.smartup.online",
        filial_id="101",
        isolation_confirmed=True,
        ttl_seconds=300,
        now=now,
    )
    boundary.verify_authorization(
        auth,
        environment="sandbox",
        api_origin="https://app-api.smartup.online",
        filial_id="101",
        now=now + timedelta(seconds=60),
    )
    with pytest.raises(SecurityError, match="organization scope mismatch"):
        boundary.verify_authorization(
            auth,
            environment="sandbox",
            api_origin="https://app-api.smartup.online",
            filial_id="999",
            now=now,
        )
    with pytest.raises(SecurityError, match="expired"):
        boundary.verify_authorization(
            auth,
            environment="sandbox",
            api_origin="https://app-api.smartup.online",
            filial_id="101",
            now=now + timedelta(minutes=10),
        )
    boundary.revoke_authorization("auth-1")
    with pytest.raises(SecurityError, match="revoked"):
        boundary.verify_authorization(
            auth,
            environment="sandbox",
            api_origin="https://app-api.smartup.online",
            filial_id="101",
            now=now,
        )
