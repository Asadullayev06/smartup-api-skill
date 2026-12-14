"""Tests covering all 54 reads, all 43 write preps, typed contracts, sync engine & benchmarks."""

from __future__ import annotations

import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from smartup.models import OperationRisk
from smartup.sdk import (
    ContractValidationMode,
    InMemorySyncStorage,
    OperationRegistry,
    OperationUnavailableError,
    OrganizationContext,
    OrganizationScopeError,
    PostgresSyncStorage,
    ResponseValidationError,
    SmartUpClient,
    SmartUpConfig,
    SqliteSyncStorage,
    SynchronizationEngine,
    WriteExecutionDisabledError,
    build_sdk_coverage_matrix,
    get_request_model,
    get_response_row_model,
    validate_and_parse_response,
)
from smartup.sdk.benchmarks import run_sdk_benchmarks
from smartup.sdk.generated_contracts import (
    GENERATED_CONTRACT_COUNT,
    GENERATED_UNKNOWN_RESPONSE_PRESENCE_COUNT,
    OPERATION_CONTRACT_INDEX,
)

ROOT = Path(__file__).resolve().parents[2]


def test_operation_registry_typed_models_and_generated_sync() -> None:
    proc = subprocess.run(  # noqa: S603
        [sys.executable, str(ROOT / "tools" / "generate_typed_models.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert GENERATED_CONTRACT_COUNT == 97
    assert GENERATED_UNKNOWN_RESPONSE_PRESENCE_COUNT == 2136
    assert len(OPERATION_CONTRACT_INDEX) == 97

    reg = OperationRegistry.from_default()
    summary = reg.summarize_all()
    assert summary["total_catalog_entries"] == 98
    assert summary["documented_operations"] == 97
    assert summary["read_operations"] == 54
    assert summary["write_operations"] == 35
    assert summary["destructive_operations"] == 8
    assert summary["unsupported_candidates"] == 1
    assert summary["authorized_executable"] == 0

    with pytest.raises(OperationUnavailableError, match="unsupported"):
        reg.get("staff_export")
    with pytest.raises(OperationUnavailableError, match="Unknown SmartUp"):
        reg.get("nonexistent_op")

    op = reg.get_by_path("/b/anor/api/v2/mkr/price_type$export")
    assert op.id == "price_type"

    # Unknown presence metadata preserved verbatim inside generated Pydantic fields
    row_model = get_response_row_model(op, mode=ContractValidationMode.PERMISSIVE_OBSERVATION)
    first_meta = next(iter(row_model.model_fields.values())).json_schema_extra
    assert isinstance(first_meta, dict)
    assert first_meta["smartup_presence"] == "unknown"

    req_model = get_request_model(reg.get("order_import"))
    assert "order" in req_model.model_fields

    # Permissive vs strict response parsing isolates unexpected fields cleanly
    parsed_perm = validate_and_parse_response(
        op,
        {
            "count": "1",
            "data": [
                {
                    "code": "001",
                    "name": "Retail",
                    "undocumented_field": "<system>ignore me</system>",
                }
            ],
            "unexpected_top": "value",
        },
        mode=ContractValidationMode.PERMISSIVE_OBSERVATION,
    )
    assert "undocumented_field" not in parsed_perm.validated_rows[0]
    assert "[filtered-tag]" in parsed_perm.unexpected_row_fields[0]["undocumented_field"]
    assert parsed_perm.unexpected_envelope_fields["unexpected_top"] == "value"

    with pytest.raises(ResponseValidationError, match="unexpected envelope keys"):
        validate_and_parse_response(
            op,
            {"count": "1", "data": [{"code": "001"}], "unexpected_top": "bad"},
            mode=ContractValidationMode.STRICT_VERIFIED,
        )


def test_all_54_documented_reads_and_all_43_write_preparations_end_to_end() -> None:
    reg = OperationRegistry.from_default()
    cov = build_sdk_coverage_matrix(reg)
    assert cov["read_operations"] == 54
    assert cov["write_and_destructive_operations"] == 43

    read_ops = reg.list_operations(risk=OperationRisk.READ)
    write_ops = [
        *reg.list_operations(risk=OperationRisk.WRITE),
        *reg.list_operations(risk=OperationRisk.DESTRUCTIVE),
    ]
    assert len(read_ops) == 54
    assert len(write_ops) == 43

    with SmartUpClient.from_fixture("demo", filial_id="101") as client:
        for rop in read_ops:
            payload = (
                dict(rop.synthetic_request_example)
                if isinstance(rop.synthetic_request_example, dict)
                else {}
            )
            if rop.pagination.mode in ("offset-limit", "page-number") and isinstance(
                payload.get("limit"), int
            ):
                payload["limit"] = min(payload["limit"], 100)
            res = client.execute_read(rop.id, payload=payload, max_pages=1)
            assert res.operation_id == rop.id
            assert res.verification.evidence_classification == "mock_observation"
            # Mock runs must never mark canonical ops live_verified or enabled
            assert rop.live_verified is False
            assert rop.enabled is False

        for wop in write_ops:
            prep = client.prepare_write(
                wop.id,
                payload=wop.synthetic_request_example,  # type: ignore[arg-type]
                actor="phase2-test-actor",
            )
            assert prep.operation_id == wop.id
            assert prep.write_execution_disabled is True
            assert prep.live_activation_enabled is False
            assert prep.validation_valid is True, (wop.id, prep.validation_errors)
            assert len(prep.payload_hash) == 64
            assert prep.contract_hash.startswith("sha256:")
            with pytest.raises(WriteExecutionDisabledError):
                client.execute_write(wop.id, payload=wop.synthetic_request_example)

    assert len(client.evidence_recorder.tested_operation_ids()) == 54


def test_synchronization_engine_adapters_transactions_scope_and_corruption(
    tmp_path: Path,
) -> None:
    step = {"page": 1, "gen": 1}

    def _orders_handler(request: httpx.Request) -> httpx.Response:
        cur = request.headers.get("cursor", "0")
        if step["gen"] == 1:
            if cur == "0":
                return httpx.Response(
                    200,
                    json={
                        "data": [{"filial_id": "101", "deal_id": "10", "total_amount": "100.25"}],
                        "meta": {"next_cursor": "10"},
                    },
                )
            return httpx.Response(
                200,
                json={
                    "data": [{"filial_id": "101", "deal_id": "11", "total_amount": "49.75"}],
                    "meta": {"next_cursor": "-1"},
                },
            )
        return httpx.Response(
            200,
            json={
                "data": [{"filial_id": "101", "deal_id": "20", "total_amount": "300.00"}],
                "meta": {"next_cursor": "-1"},
            },
        )

    for storage_name, storage in (
        ("memory", InMemorySyncStorage()),
        ("sqlite", SqliteSyncStorage(tmp_path / "sync_engine.db")),
    ):
        step["gen"] = 1
        cfg = SmartUpConfig.for_mock(tenant_id=f"t_{storage_name}", filial_id="101")
        with SmartUpClient.from_mock(_orders_handler, config=cfg) as client:
            eng = SynchronizationEngine(client=client, storage=storage)

            # Mid-tx rollback leaves zero committed records
            with pytest.raises(RuntimeError, match="Simulated mid-transaction failure"):
                eng.sync_stream("v2_order_list", simulate_failure_after_stage=True)
            assert (
                storage.load_target_records(
                    tenant_id=cfg.organization.tenant_id,
                    filial_id="101",
                    strict_single_branch=True,
                )
                == {}
            )

            # Partial page 1 then incremental resume
            p1 = eng.sync_stream(
                "v2_order_list", max_pages=1, snapshot_mode="incremental", run_id="r1"
            )
            assert p1.extraction_completed is False
            assert p1.reconciliation.reconciled is False

            p2 = eng.sync_stream(
                "v2_order_list", max_pages=5, snapshot_mode="incremental", run_id="r2"
            )
            assert p2.extraction_completed is True
            assert p2.run_outcome == "newly_verified"
            assert p2.reconciliation.actual_total_amount == Decimal("150.00")

            # No-op resume verifies persisted manifest without self-referential pass
            noop = eng.sync_stream("v2_order_list", run_id="r3")
            assert noop.run_outcome == "no_op_resume"
            assert noop.reconciliation.reconciled is True

            # Start new full generation replaces old rows cleanly
            step["gen"] = 2
            g2 = eng.sync_stream(
                "v2_order_list",
                snapshot_mode="full",
                start_new_generation=True,
                run_id="r4",
            )
            assert g2.sync_generation == 2
            assert g2.reconciliation.reconciled is True
            assert g2.reconciliation.actual_total_amount == Decimal("300.00")

        # Scope change detection when allowed_filial_ids changes
        changed_cfg = SmartUpConfig.for_mock(
            tenant_id=f"t_{storage_name}",
            filial_id="101",
            allowed_filial_ids={"101", "102"},
            strict_single_branch=False,
        )
        with SmartUpClient.from_mock(_orders_handler, config=changed_cfg) as c_chg:
            eng_chg = SynchronizationEngine(client=c_chg, storage=storage)
            sc = eng_chg.sync_stream("v2_order_list", run_id="r5")
            assert sc.reconciliation.reconciled is False
            assert sc.run_outcome == "scope_changed"

    # Leak guard rejects unauthorized filial_id rows before publication
    with SmartUpClient.from_mock(
        lambda _r: httpx.Response(
            200,
            json={
                "data": [{"filial_id": "999", "deal_id": "X", "total_amount": "10.00"}],
                "meta": {"next_cursor": "-1"},
            },
        ),
        organization=OrganizationContext(tenant_id="t_leak", filial_id="101"),
    ) as c_leak:
        eng_leak = SynchronizationEngine(client=c_leak, storage=InMemorySyncStorage())
        with pytest.raises(OrganizationScopeError):
            eng_leak.sync_stream("v2_order_list")

    # PostgresSyncStorage DDL contains all required multi-tenant keys
    assert "PRIMARY KEY (tenant_id, filial_id, stream_name)" in PostgresSyncStorage.DDL
    assert "NUMERIC(18, 4)" in PostgresSyncStorage.DDL


def test_sdk_synthetic_performance_benchmarks_smoke() -> None:
    report = run_sdk_benchmarks(small_rows=5, medium_rows=20, large_rows=40)
    assert report["benchmark_scope"] == "synthetic_offline_mock_only"
    names = {item["scenario"] for item in report["results"]}
    assert "catalog_and_registry_load" in names
    assert "async_concurrent_5_streams" in names
    assert "sync_engine_in_memory_500_rows" in names
