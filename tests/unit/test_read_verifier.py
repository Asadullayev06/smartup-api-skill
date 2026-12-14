from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from smartup.auth import AuthConfigurationError, AuthMode, SmartUpRuntimeConfig, load_runtime_config
from smartup.catalog import load_catalog
from smartup.models import OperationRisk
from smartup.read_verifier import (
    BOUNDED_PROBE_REGISTRY,
    AuthOutcome,
    EndpointCheckResult,
    ErrorClassification,
    OrgScopeConfidence,
    OrgScopeModel,
    OrgScopeSuspensionError,
    ProbeBlockedError,
    VerificationConfidence,
    VerificationOutcome,
    build_bounded_read_payload,
    classify_org_scope_model,
    clear_org_scope_suspension,
    load_org_scope_incident,
    resolve_project_code,
    run_read_verification,
)
from smartup.security import SecurityError

ROOT = Path(__file__).resolve().parents[2]
CANONICAL_CATALOG = ROOT / "catalog" / "catalog.json"

sys.path.insert(0, str(ROOT / "tools"))
from verify_reads import compute_exit_code  # noqa: E402


def _make_config(*, filial_code: str | None = None):
    env = {
        "SMARTUP_API_AUTH": "__PROXY_PLACEHOLDER__",
        "SMARTUP_API_AUTH_USERNAME": "syn_proxy_user",
        "SMARTUP_BASE_URL": "https://app-api.smartup.online",
        "SMARTUP_FILIAL_ID": "101",
        "SMARTUP_ENVIRONMENT": "sandbox",
        "SMARTUP_LIVE_TESTS": "1",
        "SMARTUP_ALLOW_WRITES": "false",
        "SMARTUP_TIMEZONE": "Asia/Tashkent",
        "SMARTUP_AUTH_MODE": "proxy",
    }
    if filial_code is not None:
        env["SMARTUP_FILIAL_CODE"] = filial_code
    return load_runtime_config(env)


def test_verifier_refuses_writes_destructive_and_unsupported() -> None:
    catalog = load_catalog(CANONICAL_CATALOG)
    cfg = _make_config()
    for bad_id in ("order_import", "order_change_status", "staff_export"):
        with pytest.raises(SecurityError):
            run_read_verification(catalog, cfg, operation_ids=[bad_id])


def test_library_enforces_live_opt_in_against_direct_config_f16() -> None:
    catalog = load_catalog(CANONICAL_CATALOG)
    cfg_no_opt_in = SmartUpRuntimeConfig(
        base_url="https://app-api.smartup.online",
        filial_id="101",
        environment="sandbox",
        timezone_name="Asia/Tashkent",
        auth_mode=AuthMode.PROXY,
        live_tests_enabled=False,
        allow_writes=False,
        _auth_header_value="Basic tok",
    )
    with pytest.raises(AuthConfigurationError, match="live_tests_enabled=True"):
        run_read_verification(catalog, cfg_no_opt_in, operation_ids=["price_type"])


def test_project_code_defaults_to_doc_example_f19() -> None:
    catalog = load_catalog(CANONICAL_CATALOG)
    by_id = {op.id: op for op in catalog.operations}
    price_type = by_id["price_type"]
    assert resolve_project_code(price_type) == "trade"
    assert resolve_project_code(price_type, strategy="doc_example") == "trade"
    assert resolve_project_code(price_type, strategy="path") == "anor"


def test_bounded_probe_registry_covers_all_54_reads_and_blocks_unbounded_f14() -> None:
    catalog = load_catalog(CANONICAL_CATALOG)
    official_reads = [
        op for op in catalog.operations if op.official_verified and op.risk == OperationRisk.READ
    ]
    assert len(official_reads) == 54
    assert {op.id for op in official_reads}.issubset(set(BOUNDED_PROBE_REGISTRY))

    by_id = {op.id: op for op in official_reads}
    ref_now = datetime(2026, 12, 14, 12, 0, tzinfo=ZoneInfo("Asia/Tashkent"))

    body_agg, _ = build_bounded_read_payload(
        by_id["visit_aggregated_export"], reference_now=ref_now, filial_id="101"
    )
    assert body_agg == {"from": "13/12/2026", "to": "13/12/2026", "filial_id": 101}

    body_rec, _ = build_bounded_read_payload(
        by_id["v2_reconciliation_act_export"],
        reference_now=ref_now,
        probe_inputs={"person_code": "SYN-P1", "currency_code": "860"},
    )
    assert body_rec["begin_date"] == "2026-12-13T00:00:00"
    assert body_rec["end_date"] == "2026-12-13T23:59:59"

    body_list, hdr_list = build_bounded_read_payload(by_id["v2_order_list"], reference_now=ref_now)
    assert body_list == {}
    assert hdr_list == {"limit": "1"}

    # Missing required bounds must raise ProbeBlockedError instead of sending {}
    for op_id in (
        "product_price",
        "marking_code_export",
        "v2_order_products_list",
        "v2_inventory_balance_export",
        "v2_reconciliation_act_export",
        "balance",
    ):
        with pytest.raises(ProbeBlockedError):
            build_bounded_read_payload(by_id[op_id], reference_now=ref_now)


def test_unbounded_probe_blocked_pre_transport_in_run_f14() -> None:
    catalog = load_catalog(CANONICAL_CATALOG)
    cfg = _make_config()
    called = False

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={})

    results = run_read_verification(
        catalog,
        cfg,
        operation_ids=["product_price"],
        max_requests=1,
        transport=httpx.MockTransport(handler),
    )
    assert called is False
    assert results[0].outcome == VerificationOutcome.BLOCKED
    assert results[0].error_classification == ErrorClassification.PROBE_BLOCKED.value
    assert results[0].auth_outcome == AuthOutcome.NOT_EXECUTED.value


def test_field_level_row_validation_rejects_bad_rows_f13() -> None:
    catalog = load_catalog(CANONICAL_CATALOG)
    cfg = _make_config()

    def handler(_request: httpx.Request) -> httpx.Response:
        # Envelope matches {count, data}, but row lacks required 'name' and has wrong 'code' type
        return httpx.Response(200, json={"count": "1", "data": [{"code": 999}]})

    results = run_read_verification(
        catalog,
        cfg,
        operation_ids=["price_type"],
        max_requests=1,
        transport=httpx.MockTransport(handler),
    )
    res = results[0]
    assert res.outcome == VerificationOutcome.FAILED
    assert res.auth_outcome == AuthOutcome.AUTHENTICATED.value
    assert res.envelope_valid is True
    assert res.field_contract_available is True
    assert res.field_contract_valid is False
    assert res.error_classification == ErrorClassification.FIELD_SCHEMA_MISMATCH.value
    assert res.field_validation_errors


def test_org_scope_multi_org_leak_and_mismatch_detected_f15_f18() -> None:
    catalog = load_catalog(CANONICAL_CATALOG)
    cfg = _make_config(filial_code="SYN-F1")

    def leak_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "order": [
                    {"filial_id": 101, "filial_code": "SYN-F1", "deal_id": 1},
                    {"filial_id": 999, "filial_code": "OTHER-ORG", "deal_id": 2},
                ],
                "limits": {"has_limit": "Y", "left_limit_quant": 400},
            },
        )

    results = run_read_verification(
        catalog,
        cfg,
        operation_ids=["order_export", "price_type"],
        max_requests=5,
        transport=httpx.MockTransport(leak_handler),
    )
    assert results[0].outcome == VerificationOutcome.FAILED
    assert results[0].org_scope_confidence == OrgScopeConfidence.MULTI_ORG_LEAK_DETECTED.value
    assert results[0].error_classification == ErrorClassification.ORG_SCOPE_MISMATCH.value
    # Ensure leaked org IDs/codes are NEVER published in result
    assert "999" not in json.dumps(results[0].to_dict())
    assert "OTHER-ORG" not in json.dumps(results[0].to_dict())
    # F18: Halted remaining ops
    assert results[1].outcome == VerificationOutcome.SKIPPED


def test_mock_transport_outcomes_quota_and_unknown_quota_halt_f11_f18_f20() -> None:
    catalog = load_catalog(CANONICAL_CATALOG)
    cfg = _make_config()
    expected_b64 = base64.b64encode(b"syn_proxy_user:__PROXY_PLACEHOLDER__").decode("ascii")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == f"Basic {expected_b64}"
        assert request.headers["filial_id"] == "101"
        if request.url.path.endswith("price_type$export"):
            assert request.headers["project_code"] == "trade"
            return httpx.Response(
                200,
                json={"count": "1", "data": [{"code": "SYN-PT", "name": "Synthetic Price"}]},
            )
        if request.url.path.endswith("room$export"):
            return httpx.Response(
                200,
                json={
                    "room": [],
                    "limits": {
                        "has_limit": "Y",
                        "limit_quant": "500",
                        "object_count": "500",
                        "day_range_limit": "30",
                        "request_quant": "485",
                        "left_limit_quant": "15",
                    },
                },
            )
        return httpx.Response(403, text="Forbidden")

    results = run_read_verification(
        catalog,
        cfg,
        operation_ids=["price_type", "room", "order_export"],
        max_requests=5,
        min_remaining_quota=20,
        transport=httpx.MockTransport(handler),
    )

    assert [r.outcome for r in results] == [
        VerificationOutcome.PASSED,
        VerificationOutcome.INCONCLUSIVE,
        VerificationOutcome.SKIPPED,
    ]
    assert results[0].auth_outcome == AuthOutcome.AUTHENTICATED.value
    assert results[0].field_contract_valid is True
    assert results[0].verification_confidence == VerificationConfidence.FULL_CONTRACT.value
    assert results[0].auth_transport_mode == "mock_transport"
    assert (
        results[1].verification_confidence == VerificationConfidence.INCONCLUSIVE_EMPTY_ROWS.value
    )
    assert results[1].left_limit_quant == 15

    # Unknown quota state when has_limits_object=True halts subsequent ops (F18)
    def missing_limits_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"room": [], "limits": {"has_limit": "Y"}})

    halted = run_read_verification(
        catalog,
        cfg,
        operation_ids=["room", "price_type"],
        max_requests=5,
        require_known_quota=True,
        transport=httpx.MockTransport(missing_limits_handler),
    )
    assert halted[0].outcome == VerificationOutcome.INCONCLUSIVE
    assert halted[1].outcome == VerificationOutcome.SKIPPED
    assert "unknown_quota_state" in halted[1].notes


def test_raw_server_error_text_omitted_and_unsafe_conditions_halt_f17_f18() -> None:
    catalog = load_catalog(CANONICAL_CATALOG)
    cfg = _make_config()

    def err_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("order$export"):
            return httpx.Response(
                200,
                json={
                    "error_code": 500,
                    "message": "ORA-00942 secret_tenant_table Authorization: Basic secret_xyz",
                },
            )
        return httpx.Response(500, text="Internal SQL trace for secret_user@corp")

    res_err = run_read_verification(
        catalog,
        cfg,
        operation_ids=["order_export"],
        max_requests=2,
        transport=httpx.MockTransport(err_handler),
    )
    dumped = json.dumps(res_err[0].to_dict())
    assert "ORA-00942" not in dumped
    assert "secret_tenant_table" not in dumped
    assert "secret_xyz" not in dumped
    assert res_err[0].error_classification == ErrorClassification.APP_ERROR_JSON.value

    # Redirect halts batch (F18)
    def redirect_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://evil.example.com/steal"})

    redir_res = run_read_verification(
        catalog,
        cfg,
        operation_ids=["balance", "price_type"],
        probe_inputs={"balance": {"filial_code": "SYN-F1"}},
        max_requests=5,
        transport=httpx.MockTransport(redirect_handler),
    )
    assert redir_res[0].outcome == VerificationOutcome.FAILED
    assert redir_res[1].outcome == VerificationOutcome.SKIPPED

    # 403 halts batch and omits raw server text (F17, F18)
    def forbidden_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="User alice@secret_company denied access")

    forb_res = run_read_verification(
        catalog,
        cfg,
        operation_ids=["producer", "price_type"],
        max_requests=5,
        transport=httpx.MockTransport(forbidden_handler),
    )
    assert forb_res[0].outcome == VerificationOutcome.BLOCKED
    assert "alice@secret_company" not in json.dumps(forb_res[0].to_dict())
    assert forb_res[1].outcome == VerificationOutcome.SKIPPED


def test_cli_exit_codes_never_report_blocked_or_inconclusive_as_success_f12() -> None:
    def _mk(outcome: VerificationOutcome) -> EndpointCheckResult:
        return EndpointCheckResult(
            operation_id="price_type",
            path="/b/anor/api/v2/mkr/price_type$export",
            api_version="v2-export",
            project_code_used="trade",
            outcome=outcome,
            http_status=200,
            latency_ms=10,
            row_count=0,
            has_limits_object=False,
            left_limit_quant=None,
            envelope_keys=[],
            notes="test",
        )

    assert compute_exit_code([]) == 3
    assert compute_exit_code([_mk(VerificationOutcome.BLOCKED)]) == 2
    assert compute_exit_code([_mk(VerificationOutcome.INCONCLUSIVE)]) == 3
    assert compute_exit_code([_mk(VerificationOutcome.SKIPPED)]) == 3
    assert compute_exit_code([_mk(VerificationOutcome.FAILED)]) == 1
    assert (
        compute_exit_code([_mk(VerificationOutcome.PASSED), _mk(VerificationOutcome.BLOCKED)]) == 2
    )
    assert (
        compute_exit_code([_mk(VerificationOutcome.PASSED), _mk(VerificationOutcome.FAILED)]) == 1
    )
    assert compute_exit_code([_mk(VerificationOutcome.PASSED)]) == 0


def test_persistent_org_mismatch_suspension_subsequent_process_and_clearance_f21(
    tmp_path: Path,
) -> None:
    catalog = load_catalog(CANONICAL_CATALOG)
    cfg = _make_config()
    incident_file = tmp_path / "private_incident.json"

    def mismatch_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [{"filial_id": "999", "deal_id": "5001", "status": "B#N"}],
                "meta": {"count": "1", "next_cursor": "-1"},
            },
        )

    res = run_read_verification(
        catalog,
        cfg,
        operation_ids=["v2_order_list", "price_type"],
        max_requests=5,
        transport=httpx.MockTransport(mismatch_handler),
        incident_state_path=incident_file,
    )
    assert res[0].outcome == VerificationOutcome.FAILED
    assert res[0].error_classification == ErrorClassification.ORG_SCOPE_MISMATCH.value
    assert res[1].outcome == VerificationOutcome.SKIPPED

    # Incident file persisted cleanly without unexpected org ID '999' or deal_id '5001'
    raw_incident = incident_file.read_text(encoding="utf-8")
    assert "999" not in raw_incident
    assert "5001" not in raw_incident
    loaded = load_org_scope_incident(incident_file)
    assert loaded is not None and loaded["suspended"] is True

    # Subsequent batch in the same process is rejected fail-closed
    with pytest.raises(OrgScopeSuspensionError, match="suspended"):
        run_read_verification(
            catalog,
            cfg,
            operation_ids=["price_type"],
            transport=httpx.MockTransport(
                lambda _r: httpx.Response(200, json={"count": "0", "data": []})
            ),
            incident_state_path=incident_file,
        )

    # New separate Python process is also rejected fail-closed
    sub_env = {
        **os.environ,
        "SMARTUP_INCIDENT_STATE_PATH": str(incident_file),
        "SMARTUP_LIVE_TESTS": "1",
        "SMARTUP_API_AUTH": "__PROXY_PLACEHOLDER__",
        "SMARTUP_API_AUTH_USERNAME": "syn_proxy_user",
        "SMARTUP_BASE_URL": "https://app-api.smartup.online",
        "SMARTUP_FILIAL_ID": "101",
        "SMARTUP_ENVIRONMENT": "sandbox",
    }
    proc = subprocess.run(  # noqa: S603
        [sys.executable, str(ROOT / "tools" / "verify_reads.py"), "--run", "--ops", "price_type"],
        env=sub_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 2
    assert "suspended" in proc.stderr.lower()

    # Partial / unconfirmed clearance attempts must be refused
    with pytest.raises(OrgScopeSuspensionError, match="isolation_confirmed"):
        clear_org_scope_suspension(
            operator_id="admin-1",
            review_note="Checked",
            isolation_confirmed=False,
            incident_state_path=incident_file,
        )
    with pytest.raises(OrgScopeSuspensionError, match="operator_id"):
        clear_org_scope_suspension(
            operator_id="",
            review_note="Checked",
            isolation_confirmed=True,
            incident_state_path=incident_file,
        )

    # Raw boolean/operator flags alone cannot lift suspension (F32)
    with pytest.raises(OrgScopeSuspensionError, match="LiveAuthorizationBoundary"):
        clear_org_scope_suspension(
            operator_id="admin-1",
            review_note="Attempt clear without signed boundary",
            isolation_confirmed=True,
            incident_state_path=incident_file,
        )

    # Explicit trusted LiveAuthorizationBoundary clearance lifts suspension
    from datetime import UTC, datetime

    from smartup.auth import LiveAuthorizationBoundary

    now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    boundary = LiveAuthorizationBoundary.from_bootstrap_secret(
        issuer_id="test-live-boundary",
        signing_key=b"live-auth-boundary-key-32-bytes!",
        authorized_operators={"admin-1"},
    )
    live_auth = boundary.issue_authorization(
        authorization_id="live-auth-1",
        nonce="live-nonce-1",
        operator_id="admin-1",
        environment="sandbox",
        api_origin="https://app-api.smartup.online",
        filial_id="101",
        isolation_confirmed=True,
        now=now,
    )
    cleared = clear_org_scope_suspension(
        operator_id="admin-1",
        review_note="Verified single-branch synthetic test account isolation",
        isolation_confirmed=True,
        live_authorization=live_auth,
        live_auth_boundary=boundary,
        environment="sandbox",
        api_origin="https://app-api.smartup.online",
        filial_id="101",
        incident_state_path=incident_file,
        now=now,
    )
    assert cleared["suspended"] is False
    ok_payload = {"count": "1", "data": [{"code": "SYN", "name": "N"}]}
    ok_after = run_read_verification(
        catalog,
        cfg,
        operation_ids=["price_type"],
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, json=ok_payload)),
        incident_state_path=incident_file,
        live_authorization=live_auth,
        live_auth_boundary=boundary,
        now=now,
    )
    assert ok_after[0].outcome == VerificationOutcome.PASSED


def test_concurrent_verification_halts_once_org_mismatch_recorded_f21(tmp_path: Path) -> None:
    catalog = load_catalog(CANONICAL_CATALOG)
    cfg = _make_config()
    incident_file = tmp_path / "concurrent_incident.json"

    def worker(idx: int) -> str:
        def handler(_req: httpx.Request) -> httpx.Response:
            if idx == 0:
                return httpx.Response(
                    200,
                    json={
                        "data": [{"filial_id": "888", "deal_id": "1001", "status": "B#N"}],
                        "meta": {"count": "1", "next_cursor": "-1"},
                    },
                )
            return httpx.Response(200, json={"count": "1", "data": [{"code": "P", "name": "N"}]})

        try:
            res = run_read_verification(
                catalog,
                cfg,
                operation_ids=["v2_order_list"] if idx == 0 else ["price_type"],
                transport=httpx.MockTransport(handler),
                incident_state_path=incident_file,
            )
            return res[0].outcome.value
        except OrgScopeSuspensionError:
            return "suspended"

    with ThreadPoolExecutor(max_workers=3) as pool:
        outcomes = list(pool.map(worker, [0, 1, 2]))
    assert outcomes[0] == "failed"
    assert load_org_scope_incident(incident_file)["suspended"] is True
    # Any new run after concurrent trigger must be blocked
    with pytest.raises(OrgScopeSuspensionError):
        run_read_verification(
            catalog,
            cfg,
            operation_ids=["price_type"],
            transport=httpx.MockTransport(
                lambda _r: httpx.Response(200, json={"count": "0", "data": []})
            ),
            incident_state_path=incident_file,
        )


def test_ten_verification_dimensions_and_global_vs_org_scoped_f22(tmp_path: Path) -> None:
    catalog = load_catalog(CANONICAL_CATALOG)
    by_id = {op.id: op for op in catalog.operations}
    assert classify_org_scope_model(by_id["price_type"]) == OrgScopeModel.COMPANY_GLOBAL_REFERENCE
    assert (
        classify_org_scope_model(by_id["v2_inventory_list"])
        == OrgScopeModel.COMPANY_GLOBAL_REFERENCE
    )
    assert (
        classify_org_scope_model(by_id["v2_order_list"])
        == OrgScopeModel.MULTI_FILIAL_COMPANY_STREAM
    )
    assert classify_org_scope_model(by_id["order_export"]) == OrgScopeModel.ORG_SCOPED_ECHOED
    assert classify_org_scope_model(by_id["warehouse_export"]) == OrgScopeModel.ORG_SCOPED_ECHOED
    assert classify_org_scope_model(by_id["balance"]) == OrgScopeModel.ORG_SCOPED_HEADER_ONLY

    cfg = _make_config()
    ok_payload = {"count": "1", "data": [{"code": "SYN", "name": "N"}]}
    results = run_read_verification(
        catalog,
        cfg,
        operation_ids=["price_type"],
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, json=ok_payload)),
        incident_state_path=tmp_path / "dim.json",
    )
    res = results[0]
    assert len(res.dimensions) == 10
    assert res.dimensions["authentication"] == "authenticated"
    assert res.dimensions["http_transport"] == "ok_200"
    assert res.dimensions["response_envelope"] == "valid"
    assert res.dimensions["sampled_field_validation"] == "passed"
    assert res.dimensions["request_contract"] == "bounded_spec_validated"
    assert (
        res.dimensions["organization_scope"]
        == "company_global_reference:header_only_unverified"
    )
    assert res.org_scope_model == OrgScopeModel.COMPANY_GLOBAL_REFERENCE.value


def test_cross_platform_sqlite_lock_and_corrupt_state_fail_closed_f31(tmp_path: Path) -> None:
    import stat

    from smartup.read_verifier import assert_no_org_scope_suspension, record_org_scope_incident

    incident_file = tmp_path / "corrupt.json"
    incident_file.write_text("{not-valid-json", encoding="utf-8")
    loaded = load_org_scope_incident(incident_file)
    assert loaded is not None and loaded["suspended"] is True
    with pytest.raises(OrgScopeSuspensionError, match="unreadable"):
        assert_no_org_scope_suspension(incident_file)

    ok_file = tmp_path / "private_inc.json"
    record_org_scope_incident(
        operation_id="v2_order_list",
        path="/b/anor/api/v2/mdeal/order$list",
        classification="org_mismatch",
        auth_transport_mode="mock_transport",
        notes="Mismatch detected",
        incident_state_path=ok_file,
    )
    assert ok_file.with_name(f"{ok_file.name}.lock.sqlite").exists()
    if os.name == "posix":
        mode = stat.S_IMODE(ok_file.stat().st_mode)
        assert mode == 0o600


def test_live_mode_missing_local_state_and_path_bypass_blocked_f32(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import UTC, datetime

    from smartup.auth import LiveAuthorizationBoundary
    from smartup.read_verifier import record_org_scope_incident

    catalog = load_catalog(CANONICAL_CATALOG)
    cfg = _make_config()

    # Missing local state MUST NOT authorize live requests (transport=None)
    missing_path = tmp_path / "never_created.json"
    with pytest.raises(OrgScopeSuspensionError, match="unavailable by default"):
        run_read_verification(
            catalog,
            cfg,
            operation_ids=["price_type"],
            transport=None,
            incident_state_path=missing_path,
        )

    # Caller-selected incident_state_path cannot bypass an active env-configured suspension lock
    env_lock = tmp_path / "canonical_lock.json"
    monkeypatch.setenv("SMARTUP_INCIDENT_STATE_PATH", str(env_lock))
    record_org_scope_incident(
        operation_id="v2_order_list",
        path="/b/anor/api/v2/mdeal/order$list",
        classification="org_mismatch",
        auth_transport_mode="mock_transport",
        notes="Active canonical lock",
        incident_state_path=env_lock,
    )
    clean_alt = tmp_path / "clean_override.json"
    with pytest.raises(OrgScopeSuspensionError, match="suspended"):
        run_read_verification(
            catalog,
            cfg,
            operation_ids=["price_type"],
            transport=httpx.MockTransport(
                lambda _r: httpx.Response(200, json={"count": "0", "data": []})
            ),
            incident_state_path=clean_alt,
        )

    # Even with clean state, SharedIncidentStateStore active lock blocks execution
    monkeypatch.delenv("SMARTUP_INCIDENT_STATE_PATH", raising=False)

    class _ActiveSharedStore:
        def load_incident(self) -> dict | None:
            return {"suspended": True}

        def assert_not_suspended(self) -> None:
            raise OrgScopeSuspensionError("Shared incident store suspended")

        def record_incident(self, incident: dict) -> dict:
            return incident

        def clear_incident(self, cleared: dict) -> dict:
            return cleared

    now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    boundary = LiveAuthorizationBoundary.from_bootstrap_secret(
        issuer_id="ops",
        signing_key=b"live-auth-boundary-key-32-bytes!",
        authorized_operators={"admin-1"},
    )
    auth = boundary.issue_authorization(
        authorization_id="a-shared",
        nonce="n-shared",
        operator_id="admin-1",
        environment="sandbox",
        api_origin="https://app-api.smartup.online",
        filial_id="101",
        isolation_confirmed=True,
        now=now,
    )
    with pytest.raises(OrgScopeSuspensionError, match="Shared incident store suspended"):
        run_read_verification(
            catalog,
            cfg,
            operation_ids=["price_type"],
            transport=httpx.MockTransport(
                lambda _r: httpx.Response(200, json={"count": "0", "data": []})
            ),
            incident_state_path=clean_alt,
            live_authorization=auth,
            live_auth_boundary=boundary,
            shared_incident_store=_ActiveSharedStore(),
            now=now,
        )


def test_pr1_threads_4_5_7_8_10_regressions_f35(tmp_path: Path) -> None:
    from smartup.read_verifier import classify_read_response

    catalog = load_catalog(CANONICAL_CATALOG)
    by_id = {op.id: op for op in catalog.operations}
    cfg = _make_config()

    # T4: Float quota (15.0) parsed accurately and enforces floor (<= 20)
    def float_quota_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("room$export"):
            return httpx.Response(
                200,
                json={
                    "room": [],
                    "limits": {
                        "has_limit": "Y",
                        "limit_quant": "100",
                        "object_count": "0",
                        "day_range_limit": "30",
                        "request_quant": "85",
                        "left_limit_quant": 15.0,
                    },
                },
            )
        return httpx.Response(200, json={"count": "1", "data": [{"code": "P", "name": "N"}]})

    res_t4 = run_read_verification(
        catalog,
        cfg,
        operation_ids=["room", "price_type"],
        min_remaining_quota=20,
        transport=httpx.MockTransport(float_quota_handler),
        incident_state_path=tmp_path / "t4.json",
    )
    assert res_t4[0].left_limit_quant == 15
    assert res_t4[1].outcome == VerificationOutcome.SKIPPED

    # T5: HTTP 429 keeps unreported left_limit_quant=None instead of inventing 0
    res_429 = classify_read_response(
        by_id["price_type"],
        http_status=429,
        raw_text="Too many requests",
        project_code_used="trade",
    )
    assert res_429.left_limit_quant is None
    assert res_429.outcome == VerificationOutcome.SKIPPED

    # T7: Scalar response envelope (visit_aggregated_export) validates cleanly
    res_scalar = classify_read_response(
        by_id["visit_aggregated_export"],
        http_status=200,
        raw_text=json.dumps({"visits": 12, "new_visits": 3}),
        project_code_used="trade",
    )
    assert res_scalar.outcome == VerificationOutcome.PASSED
    assert res_scalar.field_contract_valid is True

    # T8: Missing expected limits envelope fails instead of reporting passed
    res_missing_limits = classify_read_response(
        by_id["balance"],
        http_status=200,
        raw_text=json.dumps({"balance": [{}]}),
        project_code_used="anor",
    )
    assert res_missing_limits.outcome == VerificationOutcome.FAILED
    assert res_missing_limits.envelope_valid is False

    # T10: --run --ops with zero IDs exits non-zero (argparse nargs='+')
    proc = subprocess.run(  # noqa: S603
        [sys.executable, str(ROOT / "tools" / "verify_reads.py"), "--run", "--ops"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 2

