"""Comprehensive unit & async tests for SmartUp Phase 2 Core SDK (Sections 5–16, 21)."""

from __future__ import annotations

import asyncio
import base64
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from smartup.auth import SharedIncidentStateStore
from smartup.read_verifier import OrgScopeConfidence
from smartup.sdk import (
    AntigravityProxyAuthProvider,
    ApplicationError,
    AsyncSmartUpClient,
    AuthenticationError,
    BasicAuthProvider,
    ConfigurationError,
    IncidentSuspensionError,
    IncompleteExportError,
    MockCredentialProvider,
    OperationUnavailableError,
    OrganizationContext,
    OrganizationScopeError,
    PaginationCompleteness,
    PaginationError,
    PermissionDeniedError,
    QuotaExceededError,
    QuotaManager,
    QuotaStatus,
    RedirectRejectedError,
    RequestTimeoutError,
    RequestValidationError,
    SmartUpClient,
    SmartUpConfig,
    TransportError,
    UnknownQuotaStateError,
    WriteExecutionDisabledError,
    iter_date_windows,
    normalize_boolean_flag,
    normalize_currency_code,
    normalize_decimal,
    normalize_identifier,
    normalize_temporal,
)


class _DummyIncidentStore(SharedIncidentStateStore):
    def __init__(self, *, suspended: bool = False) -> None:
        self.suspended = suspended

    def load_incident(self) -> dict[str, Any] | None:
        return {"suspended": self.suspended} if self.suspended else None

    def assert_not_suspended(self) -> None:
        if self.suspended:
            from smartup.read_verifier import OrgScopeSuspensionError

            raise OrgScopeSuspensionError("Simulated active shared incident")

    def record_incident(self, incident: dict[str, Any]) -> dict[str, Any]:
        self.suspended = True
        return incident

    def clear_incident(self, cleared: dict[str, Any]) -> dict[str, Any]:
        self.suspended = False
        return cleared


def test_client_lifecycle_no_silent_network_and_fixture_parity() -> None:
    # Never silently construct live HTTP transport when transport is omitted
    with pytest.raises(OperationUnavailableError, match="Live network transport is disabled"):
        SmartUpClient()
    with pytest.raises(OperationUnavailableError, match="Live async network transport is disabled"):
        AsyncSmartUpClient()

    # Desired prompt quickstart interface
    with SmartUpClient.from_fixture("demo") as client:
        res = client.execute_read(
            "v2_inventory_list",
            payload={"product_ids": [3001, 3002]},
        )
        assert res.completed is True
        assert res.verification.evidence_classification == "mock_observation"
        assert len(res.rows) >= 1
        assert client.evidence_recorder.tested_operation_ids() == {"v2_inventory_list"}

    # Closed client refuses subsequent calls
    with pytest.raises(OperationUnavailableError, match="already been closed"):
        client.execute_read("v2_inventory_list", payload={"product_ids": [3001]})

    async def _run_async() -> tuple[int, bool, str]:
        async with AsyncSmartUpClient.from_fixture("demo") as aclient:
            ares = await aclient.execute_read(
                "v2_inventory_list",
                payload={"product_ids": [3001, 3002]},
            )
            streamed = [r async for r in aclient.iter_read_rows("price_type", payload={"limit": 1})]
            return len(streamed), ares.completed, ares.verification.evidence_classification

    s_count, a_comp, a_ev = asyncio.run(_run_async())
    assert s_count >= 1
    assert a_comp is True
    assert a_ev == "mock_observation"


def test_auth_abstraction_whitespace_preservation_and_origin_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Mock client must not read live env secrets
    monkeypatch.setenv("SMARTUP_API_AUTH", "LIVE_SHOULD_NOT_BE_READ")
    monkeypatch.setenv("SMARTUP_API_AUTH_USERNAME", "live_user")
    mock_prov = MockCredentialProvider()
    assert mock_prov.is_live_credential is False
    assert mock_prov.get_authorization_header("https://app-api.smartup.online") == (
        "Basic [MOCK_TRANSPORT_ONLY]"
    )

    # Exact password whitespace preserved verbatim in BasicAuthProvider
    basic = BasicAuthProvider(_username="dev_user", _password="  lead trail  ")
    hdr = basic.get_authorization_header("https://app-api.smartup.online")
    assert hdr == "Basic " + base64.b64encode(b"dev_user:  lead trail  ").decode("ascii")
    assert "lead trail" not in repr(basic)
    assert "dev_user" not in repr(basic)

    # Origin boundary mismatch rejected cleanly
    with pytest.raises(AuthenticationError, match="cannot cross API origins"):
        basic.get_authorization_header("https://evil.example.com")

    proxy = AntigravityProxyAuthProvider(
        _proxy_secret_placeholder="__AGY_TOKEN__",
        _proxy_username="proxy_u",
    )
    assert proxy.get_authorization_header("https://app-api.smartup.online").startswith("Basic ")
    assert "__AGY_TOKEN__" not in repr(proxy)

    # Mock mode refuses live credential provider
    cfg = SmartUpConfig(
        organization=OrganizationContext(tenant_id="t1", filial_id="f1"),
        credential_provider=basic,
    )
    with pytest.raises(OperationUnavailableError, match="refuses live CredentialProvider"):
        SmartUpClient.from_mock(lambda _r: httpx.Response(200, json={}), config=cfg).execute_read(
            "price_type", payload={"limit": 1, "offset": 0}
        )


def test_transport_failures_redirects_retries_and_cancellation() -> None:
    # Redirect blocked
    with SmartUpClient.from_mock(
        lambda _r: httpx.Response(302, headers={"Location": "https://evil.example"})
    ) as c_redir, pytest.raises(RedirectRejectedError, match="redirect rejected"):
        c_redir.execute_read("price_type", payload={"limit": 1, "offset": 0})

    # Timeout mapped cleanly
    def _timeout(_req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("simulated timeout")

    with SmartUpClient.from_mock(_timeout) as c_to:
        with pytest.raises(RequestTimeoutError) as exc_info:
            c_to.execute_read("price_type", payload={"limit": 1, "offset": 0})
        assert exc_info.value.retryable is True

    # Malformed JSON & oversized response rejected cleanly
    with (
        SmartUpClient.from_mock(lambda _r: httpx.Response(200, text="<html>bad")) as c_html,
        pytest.raises(TransportError, match="Malformed JSON"),
    ):
        c_html.execute_read("price_type", payload={"limit": 1, "offset": 0})

    small_cfg = SmartUpConfig.for_mock(max_response_bytes=32, max_retries=0)
    with SmartUpClient.from_mock(
        lambda _r: httpx.Response(200, json={"count": "1", "data": [{"code": "x" * 100}]}),
        config=small_cfg,
    ) as c_big, pytest.raises(TransportError, match="max_response_bytes"):
        c_big.execute_read("price_type", payload={"limit": 1, "offset": 0})

    # Bounded read retry recovers after transient 503 and tracks retry_count
    calls = {"n": 0}

    def _flaky_503(_req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503, json={})
        return httpx.Response(200, json={"count": "1", "data": [{"code": "001"}]})

    retry_cfg = SmartUpConfig.for_mock(max_retries=2)
    with SmartUpClient.from_mock(_flaky_503, config=retry_cfg) as c_retry:
        res = c_retry.execute_read("price_type", payload={"limit": 1, "offset": 0})
        assert res.verification.retry_count == 1
        assert len(res.rows) == 1

    # Async cancellation propagates cleanly without swallowing CancelledError
    class _CancellingTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            raise asyncio.CancelledError

    async def _cancel_test() -> None:
        async with AsyncSmartUpClient.from_mock(_CancellingTransport()) as ac:
            with pytest.raises(asyncio.CancelledError):
                await ac.execute_read("price_type", payload={"limit": 1, "offset": 0})

    asyncio.run(_cancel_test())


def test_http_and_app_error_classification_without_secret_leaks() -> None:
    with SmartUpClient.from_mock(lambda _r: httpx.Response(401, json={"error": "bad"})) as c401:
        with pytest.raises(AuthenticationError) as e401:
            c401.execute_read("price_type", payload={"limit": 1, "offset": 0})
        assert e401.value.http_status == 401

    with SmartUpClient.from_mock(lambda _r: httpx.Response(403, json={"error": "denied"})) as c403:
        with pytest.raises(PermissionDeniedError) as e403:
            c403.execute_read("price_type", payload={"limit": 1, "offset": 0})
        assert e403.value.http_status == 403

    with SmartUpClient.from_mock(
        lambda _r: httpx.Response(
            200,
            json={"error_code": 77, "message": "Authorization: Basic SECRET123 secret raw row"},
        )
    ) as c_app:
        with pytest.raises(ApplicationError) as e_app:
            c_app.execute_read("price_type", payload={"limit": 1, "offset": 0})
        san = e_app.value.to_sanitized_dict()
        assert "SECRET123" not in san["message"]
        assert san["details"]["error_code"] == 77


def test_pagination_strategies_cycle_duplicate_and_budget_completeness() -> None:
    # 30-day window blocks empty {}
    with (
        SmartUpClient.from_fixture("demo") as c,
        pytest.raises(RequestValidationError, match="Empty \\{\\}"),
    ):
        c.execute_read("order_export", payload={})

    # Cursor-headers cycle & duplicate page detection
    with SmartUpClient.from_mock(
        lambda _r: httpx.Response(200, json={"data": [], "meta": {"next_cursor": "0"}})
    ) as c_cyc, pytest.raises(PaginationError, match="cursor_cycle_detected"):
        c_cyc.execute_read("v2_inventory_list", payload={}, max_pages=5)

    with SmartUpClient.from_mock(
        lambda req: httpx.Response(
            200,
            json={
                "data": [{"product_id": "1", "code": "001"}],
                "meta": {"next_cursor": str(int(req.headers["cursor"]) + 1)},
            },
        )
    ) as c_dup_page, pytest.raises(PaginationError, match="duplicate_page_detected"):
        c_dup_page.execute_read("v2_inventory_list", payload={}, max_pages=5)

    # Budget exhaustion yields completed=False; require_complete=True raises IncompleteExportError
    with SmartUpClient.from_mock(
        lambda req: httpx.Response(
            200,
            json={
                "data": [{"product_id": str(req.headers["cursor"]), "code": req.headers["cursor"]}],
                "meta": {"next_cursor": str(int(req.headers["cursor"]) + 1)},
            },
        )
    ) as c_part:
        partial = c_part.execute_read("v2_inventory_list", payload={}, max_pages=2)
        assert partial.completed is False
        assert partial.pagination.completeness == PaginationCompleteness.INCOMPLETE_BUDGET
        with pytest.raises(IncompleteExportError):
            c_part.execute_read(
                "v2_inventory_list", payload={}, max_pages=2, require_complete=True
            )

    # Page-number must not assume short non-empty page is final
    seen_pages: list[int] = []

    def _pnum(req: httpx.Request) -> httpx.Response:
        import json

        pno = json.loads(req.content)["page_number"]
        seen_pages.append(pno)
        rows = [{"deal_id": "1", "filial_id": "SYNTH_FILIAL_001"}] if pno == 1 else []
        return httpx.Response(200, json={"order": rows, "metadata": {}, "limits": {}})

    with SmartUpClient.from_mock(_pnum) as c_pnum:
        res_p = c_pnum.execute_read(
            "v2_order_v3_export", payload={"filial_code": "F1"}, max_pages=5
        )
        assert seen_pages == [1, 2]
        assert res_p.completed is True

    # Date window helper
    from datetime import date

    wins = iter_date_windows(date(2026, 12, 1), date(2026, 12, 3), window_days=2)
    assert len(wins) == 2
    assert wins[0] == ("01.12.2026 00:00:00", "02.12.2026 23:59:59")


def test_shared_quota_manager_async_concurrency_and_unknown_quota() -> None:
    now_t = {"val": 100.0}
    qm = QuotaManager(
        max_requests=3,
        quota_floor=5,
        require_known_quota=True,
        clock=lambda: now_t["val"],
    )

    async def _concurrent_calls() -> tuple[int, int]:
        async with AsyncSmartUpClient(
            config=SmartUpConfig.for_mock(max_retries=0),
            transport=httpx.MockTransport(
                lambda _r: httpx.Response(
                    200,
                    json={
                        "data": [{"product_id": "1"}],
                        "meta": {"next_cursor": "-1"},
                    },
                )
            ),
            quota_manager=qm,
        ) as ac:
            outcomes = await asyncio.gather(
                *[ac.execute_read("v2_inventory_list", payload={}) for _ in range(5)],
                return_exceptions=True,
            )
            ok = sum(1 for o in outcomes if not isinstance(o, Exception))
            q_err = sum(1 for o in outcomes if isinstance(o, QuotaExceededError))
            return ok, q_err

    ok_cnt, q_cnt = asyncio.run(_concurrent_calls())
    assert ok_cnt == 3
    assert q_cnt == 2

    # Unknown quota rejected when require_known_quota=True on expects_limits_object endpoint
    qm_strict = QuotaManager(max_requests=10, quota_floor=5, require_known_quota=True)
    with pytest.raises(UnknownQuotaStateError):
        qm_strict.observe_response(
            "room",
            payload={"room": []},
            http_status=200,
            expects_limits_object=True,
        )

    # HTTP 429 cooldown respects injectable clock
    qm_rl = QuotaManager(max_requests=10, clock=lambda: now_t["val"])
    with pytest.raises(QuotaExceededError):
        qm_rl.observe_response(
            "price_type",
            payload=None,
            http_status=429,
            headers={"Retry-After": "15"},
        )
    assert qm_rl.last_state.status == QuotaStatus.RATE_LIMITED
    with pytest.raises(QuotaExceededError, match="rate-limited"):
        qm_rl.acquire_sync("price_type")
    now_t["val"] += 16.0
    qm_rl.acquire_sync("price_type")


def test_organization_isolation_incident_store_and_write_blocks() -> None:
    # Distinguish filial_id vs filial_code & reject secret-ish invalid configs
    with pytest.raises(ConfigurationError):
        OrganizationContext(tenant_id="", filial_id="101")
    ctx = OrganizationContext(tenant_id="t1", filial_id="101", filial_code="CODE-A")
    assert "<redacted>" in repr(ctx)

    # Sibling filial mismatch raises OrganizationScopeError
    with SmartUpClient.from_mock(
        lambda _r: httpx.Response(
            200,
            json={
                "data": [{"filial_id": "999", "deal_id": "10"}],
                "meta": {"next_cursor": "-1"},
            },
        ),
        organization=ctx,
    ) as c_leak, pytest.raises(OrganizationScopeError, match="outside authorized"):
        c_leak.execute_read("v2_order_list", payload={})

    # Company-global reference operation works cleanly with row without filial_id
    with SmartUpClient.from_fixture("demo", filial_id="101") as c_ref:
        ref_res = c_ref.prices.export_price_types({"limit": 1, "offset": 0})
        assert ref_res.org_scope.confidence == OrgScopeConfidence.HEADER_ONLY_UNVERIFIED

    # Active incident suspension blocks execution fail-closed
    store = _DummyIncidentStore(suspended=True)
    with SmartUpClient.from_mock(
        lambda _r: httpx.Response(200, json={"data": [], "meta": {"next_cursor": "-1"}}),
        shared_incident_store=store,
    ) as c_inc, pytest.raises(IncidentSuspensionError):
        c_inc.execute_read("v2_inventory_list", payload={})

    # Write execution always disabled even if config attempts allow_writes=True
    bad_cfg = SmartUpConfig(
        organization=ctx,
        allow_writes=True,
        write_transport_enabled=True,
    )
    with SmartUpClient.from_mock(
        lambda _r: httpx.Response(200, json={}), config=bad_cfg
    ) as c_write, pytest.raises(WriteExecutionDisabledError):
        c_write.execute_write("order_import", payload={})


def test_lossless_normalization_helpers(tmp_path: Path) -> None:
    assert normalize_decimal("12500.5000") == Decimal("12500.5000")
    assert normalize_decimal("") is None
    with pytest.raises(ValueError, match="boolean"):
        normalize_decimal(True)
    with pytest.raises(ValueError, match="non-finite"):
        normalize_decimal(float("nan"))

    assert normalize_identifier("00042") == "00042"
    assert normalize_currency_code("") is None
    assert normalize_currency_code(None) is None
    assert normalize_boolean_flag("Y") is True
    assert normalize_boolean_flag("N") is False
    assert normalize_boolean_flag("weird") is None

    dt = normalize_temporal("14.12.2026 15:30:00", timezone_name="Asia/Tashkent")
    assert dt is not None and dt.tzinfo is not None
    d = normalize_temporal("14/12/2026")
    assert str(d) == "2026-12-14"
