"""Tests covering all 54 reads, all 43 write preps, typed contracts, sync engine & benchmarks."""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from smartup.models import OperationRisk
from smartup.sdk import (
    ConfigurationError,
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
    TransportError,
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
                    stream_name="v2_order_list",
                    authorized_filial_ids=frozenset({"101"}),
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

            # Start new full generation replaces old rows cleanly (monotonic generation ID)
            step["gen"] = 2
            g2 = eng.sync_stream(
                "v2_order_list",
                snapshot_mode="full",
                start_new_generation=True,
                run_id="r4",
            )
            assert g2.sync_generation == p2.sync_generation + 1
            assert g2.active_published_generation == g2.sync_generation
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


def test_f_2_02_atomic_publication_rollback_and_empty_full_snapshot(tmp_path: Path) -> None:
    for backend_idx, storage in enumerate(
        (InMemorySyncStorage(), SqliteSyncStorage(tmp_path / "f202.db"))
    ):
        state = {"mode": "gen1"}

        def _handler(
            req: httpx.Request,
            _state: dict[str, str] = state,
        ) -> httpx.Response:
            m = _state["mode"]
            c = req.headers.get("cursor", "0")
            if m == "gen1":
                return httpx.Response(
                    200,
                    json={
                        "data": [{"filial_id": "101", "deal_id": "D1", "total_amount": "100.00"}],
                        "meta": {"next_cursor": "-1"},
                    },
                )
            if m == "fail_500":
                return httpx.Response(500, json={"error": "upstream down"})
            if m == "two_pages":
                if c == "0":
                    return httpx.Response(
                        200,
                        json={
                            "data": [
                                {"filial_id": "101", "deal_id": "D2", "total_amount": "20.00"}
                            ],
                            "meta": {"next_cursor": "2"},
                        },
                    )
                return httpx.Response(
                    200,
                    json={
                        "data": [{"filial_id": "101", "deal_id": "D3", "total_amount": "30.00"}],
                        "meta": {"next_cursor": "-1"},
                    },
                )
            if m == "empty":
                return httpx.Response(200, json={"data": [], "meta": {"next_cursor": "-1"}})
            raise AssertionError(f"Unknown mode {m!r}")

        cfg = SmartUpConfig.for_mock(
            tenant_id=f"t202_{backend_idx}",
            filial_id="101",
            max_retries=0,
        )
        with SmartUpClient.from_mock(_handler, config=cfg) as client:
            eng = SynchronizationEngine(client=client, storage=storage)
            r1 = eng.sync_stream("v2_order_list", snapshot_mode="full", run_id="g1")
            assert r1.reconciliation.reconciled is True
            assert r1.active_published_generation == 1

            # 1. Failure before staging (HTTP 500) preserves active gen 1
            state["mode"] = "fail_500"
            with pytest.raises(TransportError):
                eng.sync_stream(
                    "v2_order_list",
                    snapshot_mode="full",
                    start_new_generation=True,
                    run_id="fail_pre",
                )
            loaded = storage.load_target_records(
                tenant_id=cfg.organization.tenant_id,
                stream_name="v2_order_list",
                authorized_filial_ids=frozenset({"101"}),
            )
            assert loaded == {("101", "D1"): Decimal("100.00")}

            # 2. Failure after stage preserves active gen 1
            state["mode"] = "two_pages"
            with pytest.raises(RuntimeError, match="Simulated mid-transaction"):
                eng.sync_stream(
                    "v2_order_list",
                    snapshot_mode="full",
                    start_new_generation=True,
                    simulate_failure_after_stage=True,
                    run_id="fail_stage",
                )
            loaded = storage.load_target_records(
                tenant_id=cfg.organization.tenant_id,
                stream_name="v2_order_list",
                authorized_filial_ids=frozenset({"101"}),
            )
            assert loaded == {("101", "D1"): Decimal("100.00")}

            # 3. Incomplete pagination preserves active gen 1
            inc = eng.sync_stream(
                "v2_order_list",
                snapshot_mode="full",
                start_new_generation=True,
                max_pages=1,
                run_id="inc_p1",
            )
            assert inc.extraction_completed is False
            assert inc.active_published_generation == 1
            loaded = storage.load_target_records(
                tenant_id=cfg.organization.tenant_id,
                stream_name="v2_order_list",
                authorized_filial_ids=frozenset({"101"}),
            )
            assert loaded == {("101", "D1"): Decimal("100.00")}

            # 4. Mid-publication failure (after DELETE inside tx!) rolls back cleanly to gen 1
            with pytest.raises(RuntimeError, match="Simulated mid-publication"):
                eng.sync_stream(
                    "v2_order_list",
                    snapshot_mode="full",
                    start_new_generation=True,
                    simulate_failure_during_publication=True,
                    run_id="fail_pub",
                )
            loaded = storage.load_target_records(
                tenant_id=cfg.organization.tenant_id,
                stream_name="v2_order_list",
                authorized_filial_ids=frozenset({"101"}),
            )
            assert loaded == {("101", "D1"): Decimal("100.00")}

            # 5. Older generation publish conflict fails closed
            with pytest.raises(ConfigurationError, match="Generation conflict"):
                storage.publish_generation(
                    tenant_id=cfg.organization.tenant_id,
                    checkpoint_filial_id="101",
                    stream_name="v2_order_list",
                    sync_generation=1,
                    snapshot_mode="full",
                    authorized_filial_ids=frozenset({"101"}),
                    scope_digest="x",
                    strict_single_branch=True,
                    operation_id="v2_order_list",
                    filter_hash="f",
                    contract_hash="c",
                    continuation_json="",
                )

            # 6. Empty but complete full snapshot clears prior active snapshot cleanly
            state["mode"] = "empty"
            rempty = eng.sync_stream(
                "v2_order_list",
                snapshot_mode="full",
                start_new_generation=True,
                run_id="empty_full",
            )
            assert rempty.reconciliation.reconciled is True
            assert rempty.extraction_completed is True
            assert (
                storage.load_target_records(
                    tenant_id=cfg.organization.tenant_id,
                    stream_name="v2_order_list",
                    authorized_filial_ids=frozenset({"101"}),
                )
                == {}
            )


def test_f_2_03_scope_isolation_and_multiprocess_sqlite(tmp_path: Path) -> None:
    db_file = tmp_path / "isolated_sync.db"
    storage = SqliteSyncStorage(db_file)
    storage.init_schema()

    def _make_handler(amount: str, filial: str, deal_id: str = "SHARED_1"):
        def _h(_r: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "data": [{"filial_id": filial, "deal_id": deal_id, "total_amount": amount}],
                    "meta": {"next_cursor": "-1"},
                },
            )

        return _h

    # Sibling branch 999, branch 101 across two streams & two tenants share deal_id='SHARED_1'
    combos = (
        ("tA", "101", "stream_main", "10.00"),
        ("tA", "101", "stream_archive", "20.00"),
        ("tA", "999", "stream_main", "30.00"),
        ("tB", "101", "stream_main", "40.00"),
    )
    for tid, fid, stream_n, amt in combos:
        with SmartUpClient.from_mock(
            _make_handler(amt, fid),
            config=SmartUpConfig.for_mock(tenant_id=tid, filial_id=fid),
        ) as c:
            out = SynchronizationEngine(client=c, storage=storage).sync_stream(
                "v2_order_list", stream_name=stream_n, snapshot_mode="full"
            )
            assert out.reconciliation.reconciled is True

    # Full replacement of (tA, 101, stream_main) must NOT affect archive, sibling 999, or tenant tB
    with SmartUpClient.from_mock(
        lambda _r: httpx.Response(200, json={"data": [], "meta": {"next_cursor": "-1"}}),
        config=SmartUpConfig.for_mock(tenant_id="tA", filial_id="101"),
    ) as c_clear:
        empty_res = SynchronizationEngine(client=c_clear, storage=storage).sync_stream(
            "v2_order_list",
            stream_name="stream_main",
            snapshot_mode="full",
            start_new_generation=True,
        )
        assert empty_res.reconciliation.reconciled is True

    assert (
        storage.load_target_records(
            tenant_id="tA", stream_name="stream_main", authorized_filial_ids=frozenset({"101"})
        )
        == {}
    )
    assert storage.load_target_records(
        tenant_id="tA", stream_name="stream_archive", authorized_filial_ids=frozenset({"101"})
    ) == {("101", "SHARED_1"): Decimal("20.00")}
    assert storage.load_target_records(
        tenant_id="tA", stream_name="stream_main", authorized_filial_ids=frozenset({"999"})
    ) == {("999", "SHARED_1"): Decimal("30.00")}
    assert storage.load_target_records(
        tenant_id="tB", stream_name="stream_main", authorized_filial_ids=frozenset({"101"})
    ) == {("101", "SHARED_1"): Decimal("40.00")}

    # Multi-process SQLite concurrency stress test across two real Python subprocesses
    mp_db = tmp_path / "multiprocess_sync.db"
    worker_code = (
        "import sys, httpx\n"
        "from smartup.sdk import SmartUpClient, SmartUpConfig, SqliteSyncStorage, "
        "SynchronizationEngine\n"
        "db_p, worker_id = sys.argv[1], sys.argv[2]\n"
        "def h(_r):\n"
        "    rows = [{'filial_id': '101', 'deal_id': f'D{i}', 'total_amount': '12.50'} "
        "for i in range(10)]\n"
        "    return httpx.Response(200, json={'data': rows, 'meta': {'next_cursor': '-1'}})\n"
        "st = SqliteSyncStorage(db_p)\n"
        "cfg = SmartUpConfig.for_mock(tenant_id='t_mp', filial_id='101')\n"
        "with SmartUpClient.from_mock(h, config=cfg) as c:\n"
        "    eng = SynchronizationEngine(client=c, storage=st)\n"
        "    res = eng.sync_stream('v2_order_list', snapshot_mode='full', "
        "start_new_generation=True, run_id=worker_id)\n"
        "    assert res.reconciliation.reconciled or res.run_outcome == 'no_op_resume', res\n"
    )
    procs = [
        subprocess.Popen(  # noqa: S603
            [sys.executable, "-c", worker_code, str(mp_db), f"w{idx}"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for idx in range(2)
    ]
    for p in procs:
        out_s, err_s = p.communicate(timeout=30)
        assert p.returncode == 0, f"Worker failed: {out_s}\n{err_s}"

    final_mp = SqliteSyncStorage(mp_db).load_target_records(
        tenant_id="t_mp",
        stream_name="v2_order_list",
        authorized_filial_ids=frozenset({"101"}),
    )
    assert len(final_mp) == 10
    assert sum(final_mp.values(), Decimal("0")) == Decimal("125.00")


def test_f_2_08_sqlite_v1_to_v2_migration_and_version_guard(tmp_path: Path) -> None:
    db_path = tmp_path / "v1_legacy.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE raw_staging (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL,
            tenant_id TEXT NOT NULL,
            filial_id TEXT NOT NULL,
            stream_name TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            payload TEXT NOT NULL
        );
        CREATE TABLE fact_orders (
            tenant_id TEXT NOT NULL,
            filial_id TEXT NOT NULL,
            deal_id TEXT NOT NULL,
            external_id TEXT,
            deal_time TEXT,
            status TEXT,
            total_amount TEXT NOT NULL,
            PRIMARY KEY (tenant_id, filial_id, deal_id)
        );
        CREATE TABLE sync_checkpoints (
            tenant_id TEXT NOT NULL,
            filial_id TEXT NOT NULL,
            stream_name TEXT NOT NULL,
            next_cursor TEXT NOT NULL,
            extraction_completed INTEGER NOT NULL,
            sync_generation INTEGER NOT NULL,
            authorized_filials_digest TEXT NOT NULL,
            PRIMARY KEY (tenant_id, filial_id, stream_name)
        );
        INSERT INTO sync_checkpoints(
            tenant_id, filial_id, stream_name, next_cursor,
            extraction_completed, sync_generation, authorized_filials_digest
        ) VALUES ('t_v1', '101', 'orders_custom', '-1', 1, 3, 'digest_v1');
        INSERT INTO fact_orders(
            tenant_id, filial_id, deal_id, external_id, deal_time, status, total_amount
        ) VALUES ('t_v1', '101', 'V1_ORDER_1', 'EXT1', '2026-01-01', 'B', '999.1234');
        """
    )
    conn.commit()
    conn.close()

    uninitialized = SqliteSyncStorage.__new__(SqliteSyncStorage)
    uninitialized.db_path = db_path
    assert uninitialized.schema_version() == 1

    storage = SqliteSyncStorage(db_path)
    assert storage.schema_version() == 2

    # Idempotent re-init preserves rows cleanly
    storage.init_schema()
    migrated = storage.load_target_records(
        tenant_id="t_v1",
        stream_name="orders_custom",
        authorized_filial_ids=frozenset({"101"}),
    )
    assert migrated == {("101", "V1_ORDER_1"): Decimal("999.1234")}

    # Future unsupported schema version (> 2) fails closed
    conn2 = sqlite3.connect(db_path)
    conn2.execute(
        "INSERT INTO sync_schema_migrations(version, description) VALUES (99, 'future')"
    )
    conn2.commit()
    conn2.close()
    with pytest.raises(ConfigurationError, match="newer than supported"):
        SqliteSyncStorage(db_path)

