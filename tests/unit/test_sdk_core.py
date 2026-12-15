"""Comprehensive unit & async tests for SmartUp Phase 2 Core SDK (Sections 5–16, 21)."""

from __future__ import annotations

import asyncio
import base64
import inspect
import socket
import tempfile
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
    BoundedDigestSet,
    ConfigurationError,
    ContinuationState,
    DeterministicFaultTransport,
    ExecutionMode,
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
    StreamPage,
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
    from smartup.sdk import AsyncDeterministicFaultTransport

    class _CancellingTransport(AsyncDeterministicFaultTransport):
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


def test_f_2_01_offline_network_boundary_and_fault_transport(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _deny_network(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("Real network connection/DNS must never be opened in offline tests")

    monkeypatch.setattr(socket, "create_connection", _deny_network)
    monkeypatch.setattr(socket, "getaddrinfo", _deny_network)

    class _ArbitraryTransport(httpx.BaseTransport):
        def handle_request(self, request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={})

    # Synchronous calls must never open any socket on Linux, macOS, or Windows
    with monkeypatch.context() as mp:
        mp.setattr(socket, "socket", _deny_network)
        with pytest.raises(OperationUnavailableError, match="Real or network-capable transport"):
            SmartUpClient(transport=httpx.HTTPTransport())
        with pytest.raises(OperationUnavailableError, match="Untrusted transport"):
            SmartUpClient(transport=_ArbitraryTransport())

        ctx = OrganizationContext(tenant_id="t1", filial_id="101")
        # Proxy bypass and live credential injection rejected in offline mock mode
        with pytest.raises(ConfigurationError, match="proxy_url"):
            SmartUpConfig(
                organization=ctx,
                execution_mode=ExecutionMode.MOCK,
                proxy_url="http://127.0.0.1:8888",
            )
        with pytest.raises(ConfigurationError, match="allow_live_network"):
            SmartUpConfig(
                organization=ctx,
                execution_mode=ExecutionMode.MOCK,
                allow_live_network=True,
            )
        live_cred_cfg = SmartUpConfig(
            organization=ctx,
            execution_mode=ExecutionMode.MOCK,
            credential_provider=BasicAuthProvider(_username="u", _password="p"),
        )
        with pytest.raises(OperationUnavailableError, match="refuses live CredentialProvider"):
            SmartUpClient(
                config=live_cred_cfg,
                transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={})),
            )

        # DeterministicFaultTransport works for offline fault injection
        class _SyncTimeoutFault(DeterministicFaultTransport):
            def handle_request(self, request: httpx.Request) -> httpx.Response:
                raise httpx.ReadTimeout("Injected sync timeout", request=request)

        with (
            SmartUpClient(
                config=SmartUpConfig.for_mock(max_retries=0),
                transport=_SyncTimeoutFault(),
            ) as fc,
            pytest.raises(RequestTimeoutError),
        ):
            fc.execute_read("price_type", payload={})

    async def _check_async_reject() -> None:
        async_net = httpx.AsyncHTTPTransport()
        with pytest.raises(OperationUnavailableError, match="Real or network-capable transport"):
            AsyncSmartUpClient(transport=async_net)
        await async_net.aclose()

    asyncio.run(_check_async_reject())

    from smartup.sdk import AsyncDeterministicFaultTransport

    class _AsyncTimeoutFault(AsyncDeterministicFaultTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("Injected async timeout", request=request)

    async def _run_async_fault() -> None:
        async with AsyncSmartUpClient(
            config=SmartUpConfig.for_mock(max_retries=0),
            transport=_AsyncTimeoutFault(),
        ) as afc:
            with pytest.raises(RequestTimeoutError):
                await afc.execute_read("price_type", payload={})

    asyncio.run(_run_async_fault())


def test_f_2_04_retry_quota_accounting_continuation_and_max_rows() -> None:
    attempts = {"n": 0}

    def _flaky_handler(_r: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        if attempts["n"] < 3:
            return httpx.Response(503, json={"error": "busy"})
        return httpx.Response(
            200,
            json={"data": [{"filial_id": "101", "deal_id": "1"}], "meta": {"next_cursor": "-1"}},
        )

    qm = QuotaManager(max_requests=5)
    with SmartUpClient.from_mock(
        _flaky_handler,
        config=SmartUpConfig.for_mock(filial_id="101", max_retries=2),
        quota_manager=qm,
    ) as client:
        res = client.execute_read("v2_order_list", payload={})
        assert len(res.rows) == 1
        assert attempts["n"] == 3
        assert qm.requests_used == 3

    # HTTP 429 must not blindly retry or leak quota
    calls_429 = {"n": 0}
    now_t = {"v": 50.0}
    qm_429 = QuotaManager(max_requests=5, clock=lambda: now_t["v"])

    def _handler_429(_r: httpx.Request) -> httpx.Response:
        calls_429["n"] += 1
        return httpx.Response(429, headers={"Retry-After": "10"})

    with (
        SmartUpClient.from_mock(
            _handler_429,
            config=SmartUpConfig.for_mock(max_retries=3),
            quota_manager=qm_429,
        ) as c429,
        pytest.raises(QuotaExceededError),
    ):
        c429.execute_read("price_type", payload={})
    assert calls_429["n"] == 1
    assert qm_429.requests_used == 1

    # max_rows=3 over 2-row pages yields exact 3 rows without skipping row 4
    def _paged_orders(req: httpx.Request) -> httpx.Response:
        c = req.headers.get("cursor", "0")
        if c == "0":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"filial_id": "101", "deal_id": "1"},
                        {"filial_id": "101", "deal_id": "2"},
                    ],
                    "meta": {"next_cursor": "2"},
                },
            )
        if c == "2":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"filial_id": "101", "deal_id": "3"},
                        {"filial_id": "101", "deal_id": "4"},
                    ],
                    "meta": {"next_cursor": "-1"},
                },
            )
        raise AssertionError(f"Unexpected cursor {c!r}")

    with SmartUpClient.from_mock(
        _paged_orders,
        config=SmartUpConfig.for_mock(filial_id="101"),
    ) as cp:
        r_cap = cp.execute_read("v2_order_list", payload={}, max_rows=3, max_pages=5)
        assert [r["deal_id"] for r in r_cap.rows] == ["1", "2", "3"]
        assert r_cap.pagination.completed is False
        assert r_cap.pagination.completeness == PaginationCompleteness.INCOMPLETE_BUDGET
        assert r_cap.pagination.continuation is not None
        assert r_cap.pagination.continuation.partial_page_consumed is True
        assert r_cap.pagination.continuation.cursor == "2"

        # Corrupted / mismatched continuation rejected cleanly
        raw_cont = r_cap.pagination.continuation.to_json()
        parsed_cont = ContinuationState.from_json(raw_cont)
        assert parsed_cont.operation_id == "v2_order_list"

        with pytest.raises(PaginationError, match="Corrupted continuation"):
            ContinuationState.from_json("{bad json")
        with pytest.raises(PaginationError, match="missing 'mode'"):
            ContinuationState.from_json("{}")
        with pytest.raises(PaginationError, match="filter_hash mismatch"):
            cp.execute_read(
                "v2_order_list",
                payload={"deal_ids": [1]},
                continuation=parsed_cont,
            )


def test_f_2_05_per_row_org_ownership_and_cross_page_aggregation() -> None:
    ctx = OrganizationContext(
        tenant_id="t1",
        filial_id="101",
        filial_code="CODE-A",
        allowed_filial_ids={"101", "102"},
        filial_code_map={"101": "CODE-A", "102": "CODE-B"},
    )
    with pytest.raises(ConfigurationError, match="conflicts with filial_code_map"):
        OrganizationContext(
            tenant_id="t1",
            filial_id="101",
            filial_code="CODE-A",
            allowed_filial_ids={"101", "102"},
            filial_code_map={"101": "OTHER"},
        )

    # Mixed identified & unidentified rows must remain HEADER_ONLY_UNVERIFIED
    def _mixed_handler(_r: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [
                    {"filial_id": "101", "deal_id": "1"},
                    {"deal_id": "2"},
                ],
                "meta": {"next_cursor": "-1"},
            },
        )

    with SmartUpClient.from_mock(_mixed_handler, organization=ctx) as c_mix:
        res_mix = c_mix.execute_read("v2_order_list", payload={})
        assert res_mix.org_scope.confidence == OrgScopeConfidence.HEADER_ONLY_UNVERIFIED
        assert res_mix.org_scope.confirmed_row_count == 1
        assert res_mix.org_scope.unknown_row_count == 1

    # Contradictory filial_id vs filial_code triggers OrganizationScopeError
    def _contradict_handler(_r: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [{"filial_id": "101", "filial_code": "CODE-B", "deal_id": "1"}],
                "meta": {"next_cursor": "-1"},
            },
        )

    with (
        SmartUpClient.from_mock(_contradict_handler, organization=ctx) as c_bad,
        pytest.raises(OrganizationScopeError, match="Contradictory"),
    ):
        c_bad.execute_read("v2_order_list", payload={})

    # Cross-page downgrade: page 1 confirmed, page 2 missing filial_id -> HEADER_ONLY_UNVERIFIED
    def _cross_page_handler(req: httpx.Request) -> httpx.Response:
        if req.headers.get("cursor", "0") == "0":
            return httpx.Response(
                200,
                json={"data": [{"filial_id": "101", "deal_id": "1"}], "meta": {"next_cursor": "2"}},
            )
        return httpx.Response(
            200,
            json={"data": [{"deal_id": "2"}], "meta": {"next_cursor": "-1"}},
        )

    with SmartUpClient.from_mock(_cross_page_handler, organization=ctx) as c_xp:
        res_xp = c_xp.execute_read("v2_order_list", payload={}, max_pages=5)
        assert res_xp.org_scope.confidence == OrgScopeConfidence.HEADER_ONLY_UNVERIFIED
        assert res_xp.org_scope.confirmed_row_count == 1
        assert res_xp.org_scope.unknown_row_count == 1


def test_f_2_06_memory_bounded_streaming_and_cancellation() -> None:
    temp_dir = Path(tempfile.gettempdir())
    before_dbs = set(temp_dir.glob("smartup_dedup_*.db"))

    # Spill test directly via BoundedDigestSet + full stream_read_pages spill & cleanup
    bset = BoundedDigestSet(in_memory_cap=64)
    dups = bset.check_and_add_batch([f"id={i}" for i in range(100)] + ["id=5"])
    assert dups == ["id=5"]
    assert bset._spilled is True
    bset.close()

    def _stream_handler(req: httpx.Request) -> httpx.Response:
        c = req.headers.get("cursor", "0")
        page_num = 0 if c == "0" else int(c)
        start = page_num * 50
        rows = [{"filial_id": "101", "deal_id": str(i)} for i in range(start, start + 50)]
        nxt = str(page_num + 1) if page_num < 3 else "-1"
        return httpx.Response(200, json={"data": rows, "meta": {"next_cursor": nxt}})

    with SmartUpClient.from_mock(
        _stream_handler,
        config=SmartUpConfig.for_mock(filial_id="101"),
    ) as client:
        pages: list[StreamPage] = list(
            client.stream_read_pages(
                "v2_order_list",
                payload={},
                max_pages=10,
                dedup_memory_cap=64,
                require_complete=True,
            )
        )
        assert len(pages) == 4
        assert sum(len(p.rows) for p in pages) == 200
        assert client.last_stream_pagination is not None
        assert client.last_stream_pagination.completed is True
        assert client.last_stream_metadata is not None
        assert client.last_stream_metadata.row_count == 200

        # Early break cleans up without raising IncompleteExportError even if incomplete
        for page in client.stream_read_pages(
            "v2_order_list",
            payload={},
            max_pages=10,
            dedup_memory_cap=64,
            require_complete=True,
        ):
            assert page.page_index == 1
            break

        # Budget cutoff with require_complete=True raises IncompleteExportError
        with pytest.raises(IncompleteExportError):
            list(
                client.stream_read_pages(
                    "v2_order_list",
                    payload={},
                    max_pages=1,
                    require_complete=True,
                )
            )

    after_dbs = set(temp_dir.glob("smartup_dedup_*.db"))
    assert after_dbs - before_dbs == set()


def test_f_2_07_sync_async_module_parity_across_all_9_modules() -> None:
    expected_modules = (
        "products",
        "prices",
        "warehouses",
        "customers",
        "sales",
        "finance",
        "logistics",
        "references",
        "merchandising",
    )
    with SmartUpClient.from_fixture("demo") as sync_c:
        async def _check() -> None:
            async with AsyncSmartUpClient.from_fixture("demo") as async_c:
                for mod_name in expected_modules:
                    s_mod = getattr(sync_c, mod_name)
                    a_mod = getattr(async_c, mod_name)
                    s_methods = {
                        n: inspect.signature(getattr(s_mod, n))
                        for n in dir(s_mod)
                        if not n.startswith("_") and callable(getattr(s_mod, n))
                    }
                    a_methods = {
                        n: inspect.signature(getattr(a_mod, n))
                        for n in dir(a_mod)
                        if not n.startswith("_") and callable(getattr(a_mod, n))
                    }
                    assert set(s_methods) == set(a_methods), f"Parity mismatch in {mod_name}"
                    for m_name in s_methods:
                        assert list(s_methods[m_name].parameters) == list(
                            a_methods[m_name].parameters
                        ), f"Signature mismatch in {mod_name}.{m_name}"

                merch_res = await async_c.merchandising.export_displays({})
                assert merch_res.completed is True

        asyncio.run(_check())
        s_merch = sync_c.merchandising.export_displays({})
        assert s_merch.completed is True


def test_f_2_09_protected_extra_headers_cannot_be_overridden() -> None:
    with SmartUpClient.from_mock(lambda _r: httpx.Response(200, json={})) as client:
        for hdr in (
            "Authorization",
            "authorization",
            "Proxy-Authorization",
            "filial_id",
            "FILIAL_ID",
            "project_code",
            "Project_Code",
            "Host",
            "Content-Length",
        ):
            with pytest.raises(RequestValidationError, match="protected header"):
                client.execute_read("price_type", payload={}, extra_headers={hdr: "evil"})


def test_f_2_10_quota_manager_cross_event_loop_reuse() -> None:
    qm = QuotaManager(max_requests=10)

    async def _use_once() -> None:
        async with AsyncSmartUpClient.from_mock(
            lambda _r: httpx.Response(200, json={"count": "0", "data": []}),
            quota_manager=qm,
        ) as client:
            res = await client.execute_read("price_type", payload={})
            assert res.completed is True

    asyncio.run(_use_once())
    asyncio.run(_use_once())
    assert qm.requests_used == 2

