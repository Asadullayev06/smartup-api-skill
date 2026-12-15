"""Public SmartUpClient and AsyncSmartUpClient with fixture, mock, and sync/async parity."""

from __future__ import annotations

import asyncio
import copy
import json
from collections.abc import AsyncIterator, Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

import httpx

from smartup.auth import (
    LiveAuthorizationBoundary,
    LiveVerificationAuthorization,
    SharedIncidentStateStore,
)
from smartup.models import OperationRisk, OperationSpec
from smartup.sdk.config import OrganizationContext, SmartUpConfig
from smartup.sdk.contracts_typed import ContractValidationMode
from smartup.sdk.errors import OperationUnavailableError
from smartup.sdk.modules import (
    AsyncCustomersModule,
    AsyncFinanceModule,
    AsyncLogisticsModule,
    AsyncMerchandisingModule,
    AsyncPricesModule,
    AsyncProductsModule,
    AsyncReferencesModule,
    AsyncSalesModule,
    AsyncWarehousesModule,
    CustomersModule,
    FinanceModule,
    LogisticsModule,
    MerchandisingModule,
    PricesModule,
    ProductsModule,
    ReferencesModule,
    SalesModule,
    WarehousesModule,
)
from smartup.sdk.observability import MockEvidenceRecorder, VerificationMetadata
from smartup.sdk.pagination import ContinuationState, PaginationResult
from smartup.sdk.pipeline import (
    ReadRequest,
    ReadResult,
    StreamPage,
    WritePreparation,
    finalize_read_result,
    finalize_stream_telemetry,
    prepare_read_stage,
    prepare_write_local,
    process_read_page_stage,
)
from smartup.sdk.policy import ExecutionPolicyEngine
from smartup.sdk.quota import QuotaManager
from smartup.sdk.registry import OperationRegistry
from smartup.sdk.transport import AsyncTransportEngine, SyncTransportEngine


def _build_fixture_handler(
    registry: OperationRegistry,
    fixtures: Mapping[str, Any] | None = None,
    *,
    filial_id: str,
) -> Callable[[httpx.Request], httpx.Response]:
    """Build deterministic offline httpx mock handler from canonical synthetic examples."""
    custom_map = dict(fixtures or {})

    def _handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        try:
            op = registry.get_by_path(path)
        except OperationUnavailableError:
            return httpx.Response(404, json={"error": "unknown_path"})

        if op.id in custom_map:
            custom = custom_map[op.id]
            if callable(custom):
                payload = custom(request)
                if isinstance(payload, httpx.Response):
                    return payload
                return httpx.Response(200, json=payload)
            return httpx.Response(200, json=copy.deepcopy(custom))

        example = copy.deepcopy(op.synthetic_response_example or {})
        if not isinstance(example, dict):
            return httpx.Response(200, json={"data": []})

        req_body: dict[str, Any] = {}
        if request.content:
            try:
                loaded = json.loads(request.content.decode("utf-8"))
                if isinstance(loaded, dict):
                    req_body = loaded
            except ValueError:
                req_body = {}

        pk = op.response_schema.primary_collection_key
        past_offset = (
            op.pagination.mode == "offset-limit"
            and int(req_body.get("offset", 0) or 0) > 0
        )
        past_page = (
            op.pagination.mode == "page-number"
            and int(req_body.get("page_number", 1) or 1) > 1
        )
        if (past_offset or past_page) and pk and isinstance(example.get(pk), list):
            example[pk] = []

        # Ensure cursor-headers mock responses terminate cleanly on page 1 unless overridden.
        if op.pagination.mode == "cursor-headers":
            meta = example.get("meta")
            if isinstance(meta, dict):
                meta["next_cursor"] = "-1"
            else:
                example["meta"] = {"next_cursor": "-1"}

        # Ensure row filial_id matches active OrganizationContext for echoed org-scoped fixtures
        if pk and isinstance(example.get(pk), list):
            for row in example[pk]:
                if isinstance(row, dict) and "filial_id" in row:
                    row["filial_id"] = filial_id
        return httpx.Response(200, json=example)

    return _handler


def _load_fixture_source(
    fixture: str | Path | Mapping[str, Any],
) -> Mapping[str, Any] | None:
    if isinstance(fixture, Mapping):
        return fixture
    if isinstance(fixture, Path):
        data = json.loads(fixture.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Fixture JSON file must contain an object mapping op_id -> response")
        return data
    if fixture in ("demo", "default", "catalog"):
        return None
    p = Path(fixture)
    if p.exists():
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Fixture JSON file must contain an object mapping op_id -> response")
        return data
    raise FileNotFoundError(f"Unknown fixture preset or missing path: {fixture!r}")


class SmartUpClient:
    """Synchronous SmartUp API SDK client (mock/fixture backed in Phase 2)."""

    def __init__(
        self,
        *,
        config: SmartUpConfig | None = None,
        transport: httpx.BaseTransport | None = None,
        registry: OperationRegistry | None = None,
        quota_manager: QuotaManager | None = None,
        evidence_recorder: MockEvidenceRecorder | None = None,
        shared_incident_store: SharedIncidentStateStore | None = None,
        live_auth_boundary: LiveAuthorizationBoundary | None = None,
        live_authorization: LiveVerificationAuthorization | None = None,
    ) -> None:
        self.registry = registry or OperationRegistry.from_default()
        self.config = config or SmartUpConfig.for_mock()
        self._has_mock_transport = transport is not None
        self.quota_manager = quota_manager or QuotaManager(
            max_requests=self.config.max_requests,
            quota_floor=self.config.quota_floor,
            require_known_quota=self.config.require_known_quota,
        )
        self.evidence_recorder = evidence_recorder or MockEvidenceRecorder()
        self.policy = ExecutionPolicyEngine(
            self.config,
            shared_incident_store=shared_incident_store,
            live_auth_boundary=live_auth_boundary,
            live_authorization=live_authorization,
        )
        # Fail-closed transport verification happens immediately at init (never lazy network).
        self._transport = SyncTransportEngine(self.config, transport=transport)
        self._closed = False
        self.last_stream_pagination: PaginationResult | None = None
        self.last_stream_metadata: VerificationMetadata | None = None

        # Typed domain-module wrappers (all 9 SmartUp domains)
        self.products = ProductsModule(self)
        self.prices = PricesModule(self)
        self.warehouses = WarehousesModule(self)
        self.customers = CustomersModule(self)
        self.sales = SalesModule(self)
        self.finance = FinanceModule(self)
        self.logistics = LogisticsModule(self)
        self.references = ReferencesModule(self)
        self.merchandising = MerchandisingModule(self)

    @classmethod
    def from_fixture(
        cls,
        fixture: str | Path | Mapping[str, Any] = "demo",
        *,
        tenant_id: str = "synth_tenant",
        filial_id: str = "SYNTH_FILIAL_001",
        filial_code: str | None = None,
        allowed_filial_ids: set[str] | frozenset[str] | None = None,
        strict_single_branch: bool = True,
        filial_code_map: Mapping[str, str] | None = None,
        registry: OperationRegistry | None = None,
        max_requests: int = 100,
    ) -> SmartUpClient:
        """Create an offline synthetic fixture client requiring zero credentials."""
        reg = registry or OperationRegistry.from_default()
        custom = _load_fixture_source(fixture)
        cfg = SmartUpConfig.for_mock(
            tenant_id=tenant_id,
            filial_id=filial_id,
            filial_code=filial_code,
            allowed_filial_ids=allowed_filial_ids,
            strict_single_branch=strict_single_branch,
            filial_code_map=filial_code_map,
            max_requests=max_requests,
        )
        handler = _build_fixture_handler(reg, custom, filial_id=filial_id)
        return cls(config=cfg, transport=httpx.MockTransport(handler), registry=reg)

    @classmethod
    def from_mock(
        cls,
        handler_or_transport: Callable[[httpx.Request], httpx.Response] | httpx.BaseTransport,
        *,
        config: SmartUpConfig | None = None,
        organization: OrganizationContext | None = None,
        registry: OperationRegistry | None = None,
        quota_manager: QuotaManager | None = None,
        shared_incident_store: SharedIncidentStateStore | None = None,
    ) -> SmartUpClient:
        """Construct a client wired to an explicit mock handler or validated test transport."""
        transport = (
            handler_or_transport
            if isinstance(handler_or_transport, httpx.BaseTransport)
            else httpx.MockTransport(handler_or_transport)
        )
        if config is not None:
            cfg = config
        elif organization is not None:
            cfg = SmartUpConfig(organization=organization)
        else:
            cfg = SmartUpConfig.for_mock()
        return cls(
            config=cfg,
            transport=transport,
            registry=registry,
            quota_manager=quota_manager,
            shared_incident_store=shared_incident_store,
        )

    def __enter__(self) -> SmartUpClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        if not self._closed:
            self._transport.close()
            self._closed = True

    def _assert_open(self) -> None:
        if self._closed:
            raise OperationUnavailableError("SmartUpClient has already been closed")

    def stream_read_pages(
        self,
        operation_id: str,
        *,
        payload: dict[str, Any] | None = None,
        max_pages: int = 10,
        max_rows: int | None = None,
        page_size: int | None = None,
        start_cursor: str = "0",
        start_offset: int | None = None,
        start_page_number: int | None = None,
        continuation: ContinuationState | None = None,
        sync_generation: int = 1,
        scope_digest: str = "",
        dedup_memory_cap: int = 20_000,
        extra_headers: dict[str, str] | None = None,
        validation_mode: ContractValidationMode = ContractValidationMode.PERMISSIVE_OBSERVATION,
        require_complete: bool = False,
    ) -> Iterator[StreamPage]:
        """Stream StreamPage frames without retaining row history or envelopes in memory."""
        self._assert_open()
        req = ReadRequest(
            operation_id=operation_id,
            payload=dict(payload or {}) if payload is not None else {},
            max_pages=max_pages,
            max_rows=max_rows,
            page_size=page_size,
            start_cursor=start_cursor,
            start_offset=start_offset,
            start_page_number=start_page_number,
            continuation=continuation,
            sync_generation=sync_generation,
            scope_digest=scope_digest,
            dedup_memory_cap=dedup_memory_cap,
            extra_headers=dict(extra_headers or {}),
            validation_mode=validation_mode,
            require_complete=require_complete,
        )
        ctx = prepare_read_stage(
            req,
            registry=self.registry,
            config=self.config,
            policy=self.policy,
            has_mock_transport=self._has_mock_transport,
            retain_history=False,
        )
        op: OperationSpec = ctx.operation
        self.last_stream_pagination = None
        self.last_stream_metadata = None
        completed_naturally = False
        error_raised = False
        try:
            page_idx = 0
            while True:
                body, page_hdrs = ctx.tracker.build_page_request()
                headers = {**ctx.base_headers, **page_hdrs}
                resp, retries = self._transport.send(
                    operation_id=op.id,
                    method=op.http_method,
                    path=op.path,
                    headers=headers,
                    json_body=body,
                    risk=op.risk,
                    retry_safety_note=op.retry_safety,
                    quota_manager=self.quota_manager,
                )
                cont, norm_rows, raw_rows = process_read_page_stage(
                    ctx,
                    response=resp,
                    retries_used=retries,
                    request_body=body,
                    config=self.config,
                    policy=self.policy,
                    quota_manager=self.quota_manager,
                )
                page_idx += 1
                assert ctx.last_org_outcome is not None
                yield StreamPage(
                    page_index=page_idx,
                    rows=norm_rows,
                    raw_rows=raw_rows,
                    pagination=ctx.tracker.build_result(),
                    quota=ctx.last_quota,
                    org_scope=ctx.last_org_outcome,
                )
                if not cont:
                    completed_naturally = True
                    break
        except BaseException:
            error_raised = True
            raise
        finally:
            if not error_raised:
                pag, meta, _, _ = finalize_stream_telemetry(
                    ctx,
                    registry=self.registry,
                    config=self.config,
                    recorder=self.evidence_recorder,
                    enforce_completion=completed_naturally,
                )
                self.last_stream_pagination = pag
                self.last_stream_metadata = meta
            else:
                ctx.tracker.close()

    def iter_read_pages(
        self,
        operation_id: str,
        *,
        payload: dict[str, Any] | None = None,
        max_pages: int = 10,
        max_rows: int | None = None,
        page_size: int | None = None,
        start_cursor: str = "0",
        start_offset: int | None = None,
        start_page_number: int | None = None,
        continuation: ContinuationState | None = None,
        sync_generation: int = 1,
        scope_digest: str = "",
        dedup_memory_cap: int = 20_000,
        extra_headers: dict[str, str] | None = None,
        validation_mode: ContractValidationMode = ContractValidationMode.PERMISSIVE_OBSERVATION,
        require_complete: bool = False,
    ) -> Iterator[tuple[dict[str, Any], ...]]:
        """Yield normalized page row tuples lazily with bounded memory."""
        for page in self.stream_read_pages(
            operation_id,
            payload=payload,
            max_pages=max_pages,
            max_rows=max_rows,
            page_size=page_size,
            start_cursor=start_cursor,
            start_offset=start_offset,
            start_page_number=start_page_number,
            continuation=continuation,
            sync_generation=sync_generation,
            scope_digest=scope_digest,
            dedup_memory_cap=dedup_memory_cap,
            extra_headers=extra_headers,
            validation_mode=validation_mode,
            require_complete=require_complete,
        ):
            yield page.rows

    def iter_read_rows(
        self,
        operation_id: str,
        *,
        payload: dict[str, Any] | None = None,
        max_pages: int = 10,
        max_rows: int | None = None,
        page_size: int | None = None,
        start_cursor: str = "0",
        start_offset: int | None = None,
        start_page_number: int | None = None,
        continuation: ContinuationState | None = None,
        sync_generation: int = 1,
        scope_digest: str = "",
        dedup_memory_cap: int = 20_000,
        extra_headers: dict[str, str] | None = None,
        validation_mode: ContractValidationMode = ContractValidationMode.PERMISSIVE_OBSERVATION,
        require_complete: bool = False,
    ) -> Iterator[dict[str, Any]]:
        """Stream individual normalized rows across pages with bounded memory."""
        for page_rows in self.iter_read_pages(
            operation_id,
            payload=payload,
            max_pages=max_pages,
            max_rows=max_rows,
            page_size=page_size,
            start_cursor=start_cursor,
            start_offset=start_offset,
            start_page_number=start_page_number,
            continuation=continuation,
            sync_generation=sync_generation,
            scope_digest=scope_digest,
            dedup_memory_cap=dedup_memory_cap,
            extra_headers=extra_headers,
            validation_mode=validation_mode,
            require_complete=require_complete,
        ):
            yield from page_rows

    def execute_read(
        self,
        operation_id: str,
        *,
        payload: dict[str, Any],
        max_pages: int = 10,
        max_rows: int | None = None,
        page_size: int | None = None,
        start_cursor: str = "0",
        start_offset: int | None = None,
        start_page_number: int | None = None,
        continuation: ContinuationState | None = None,
        sync_generation: int = 1,
        scope_digest: str = "",
        dedup_memory_cap: int = 20_000,
        extra_headers: dict[str, str] | None = None,
        validation_mode: ContractValidationMode = ContractValidationMode.PERMISSIVE_OBSERVATION,
        require_complete: bool = False,
    ) -> ReadResult:
        """Execute a bounded read operation through the 18-stage SDK pipeline."""
        self._assert_open()
        req = ReadRequest(
            operation_id=operation_id,
            payload=payload,
            max_pages=max_pages,
            max_rows=max_rows,
            page_size=page_size,
            start_cursor=start_cursor,
            start_offset=start_offset,
            start_page_number=start_page_number,
            continuation=continuation,
            sync_generation=sync_generation,
            scope_digest=scope_digest,
            dedup_memory_cap=dedup_memory_cap,
            extra_headers=dict(extra_headers or {}),
            validation_mode=validation_mode,
            require_complete=require_complete,
        )
        ctx = prepare_read_stage(
            req,
            registry=self.registry,
            config=self.config,
            policy=self.policy,
            has_mock_transport=self._has_mock_transport,
            retain_history=True,
        )
        op = ctx.operation
        try:
            while True:
                body, page_hdrs = ctx.tracker.build_page_request()
                headers = {**ctx.base_headers, **page_hdrs}
                resp, retries = self._transport.send(
                    operation_id=op.id,
                    method=op.http_method,
                    path=op.path,
                    headers=headers,
                    json_body=body,
                    risk=op.risk,
                    retry_safety_note=op.retry_safety,
                    quota_manager=self.quota_manager,
                )
                cont, _, _ = process_read_page_stage(
                    ctx,
                    response=resp,
                    retries_used=retries,
                    request_body=body,
                    config=self.config,
                    policy=self.policy,
                    quota_manager=self.quota_manager,
                )
                if not cont:
                    break
            return finalize_read_result(
                ctx,
                registry=self.registry,
                config=self.config,
                recorder=self.evidence_recorder,
            )
        except Exception:
            ctx.tracker.close()
            raise

    def prepare_write(
        self,
        operation_id: str,
        *,
        payload: dict[str, Any] | list[Any],
        actor: str = "sdk-operator",
    ) -> WritePreparation:
        """Locally validate & bind write/destructive payloads without network execution."""
        return prepare_write_local(
            operation_id,
            payload=payload,
            actor=actor,
            registry=self.registry,
            config=self.config,
            policy=self.policy,
        )

    def execute_write(self, operation_id: str, *, payload: Any = None) -> Any:
        """Blocked fail-closed entrypoint for mutation execution in Phase 2."""
        op = self.registry.get(operation_id)
        if op.risk == OperationRisk.READ:
            raise OperationUnavailableError(
                f"Operation '{operation_id}' is a read; call execute_read()",
                operation_id=operation_id,
            )
        self.policy.assert_write_execution_blocked(op)


class AsyncSmartUpClient:
    """Asynchronous SmartUp API SDK client providing full parity with SmartUpClient."""

    def __init__(
        self,
        *,
        config: SmartUpConfig | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        registry: OperationRegistry | None = None,
        quota_manager: QuotaManager | None = None,
        evidence_recorder: MockEvidenceRecorder | None = None,
        shared_incident_store: SharedIncidentStateStore | None = None,
        live_auth_boundary: LiveAuthorizationBoundary | None = None,
        live_authorization: LiveVerificationAuthorization | None = None,
    ) -> None:
        self.registry = registry or OperationRegistry.from_default()
        self.config = config or SmartUpConfig.for_mock()
        self._has_mock_transport = transport is not None
        self.quota_manager = quota_manager or QuotaManager(
            max_requests=self.config.max_requests,
            quota_floor=self.config.quota_floor,
            require_known_quota=self.config.require_known_quota,
        )
        self.evidence_recorder = evidence_recorder or MockEvidenceRecorder()
        self.policy = ExecutionPolicyEngine(
            self.config,
            shared_incident_store=shared_incident_store,
            live_auth_boundary=live_auth_boundary,
            live_authorization=live_authorization,
        )
        self._transport = AsyncTransportEngine(self.config, transport=transport)
        self._closed = False
        self.last_stream_pagination: PaginationResult | None = None
        self.last_stream_metadata: VerificationMetadata | None = None

        self.products = AsyncProductsModule(self)
        self.prices = AsyncPricesModule(self)
        self.warehouses = AsyncWarehousesModule(self)
        self.customers = AsyncCustomersModule(self)
        self.sales = AsyncSalesModule(self)
        self.finance = AsyncFinanceModule(self)
        self.logistics = AsyncLogisticsModule(self)
        self.references = AsyncReferencesModule(self)
        self.merchandising = AsyncMerchandisingModule(self)

    @classmethod
    def from_fixture(
        cls,
        fixture: str | Path | Mapping[str, Any] = "demo",
        *,
        tenant_id: str = "synth_tenant",
        filial_id: str = "SYNTH_FILIAL_001",
        filial_code: str | None = None,
        allowed_filial_ids: set[str] | frozenset[str] | None = None,
        strict_single_branch: bool = True,
        filial_code_map: Mapping[str, str] | None = None,
        registry: OperationRegistry | None = None,
        max_requests: int = 100,
    ) -> AsyncSmartUpClient:
        reg = registry or OperationRegistry.from_default()
        custom = _load_fixture_source(fixture)
        cfg = SmartUpConfig.for_mock(
            tenant_id=tenant_id,
            filial_id=filial_id,
            filial_code=filial_code,
            allowed_filial_ids=allowed_filial_ids,
            strict_single_branch=strict_single_branch,
            filial_code_map=filial_code_map,
            max_requests=max_requests,
        )
        handler = _build_fixture_handler(reg, custom, filial_id=filial_id)
        return cls(config=cfg, transport=httpx.MockTransport(handler), registry=reg)

    @classmethod
    def from_mock(
        cls,
        handler_or_transport: Callable[[httpx.Request], Any] | httpx.AsyncBaseTransport,
        *,
        config: SmartUpConfig | None = None,
        organization: OrganizationContext | None = None,
        registry: OperationRegistry | None = None,
        quota_manager: QuotaManager | None = None,
        shared_incident_store: SharedIncidentStateStore | None = None,
    ) -> AsyncSmartUpClient:
        transport = (
            handler_or_transport
            if isinstance(handler_or_transport, httpx.AsyncBaseTransport)
            else httpx.MockTransport(handler_or_transport)
        )
        if config is not None:
            cfg = config
        elif organization is not None:
            cfg = SmartUpConfig(organization=organization)
        else:
            cfg = SmartUpConfig.for_mock()
        return cls(
            config=cfg,
            transport=transport,
            registry=registry,
            quota_manager=quota_manager,
            shared_incident_store=shared_incident_store,
        )

    async def __aenter__(self) -> AsyncSmartUpClient:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if not self._closed:
            await self._transport.aclose()
            self._closed = True

    def _assert_open(self) -> None:
        if self._closed:
            raise OperationUnavailableError("AsyncSmartUpClient has already been closed")

    async def stream_read_pages(
        self,
        operation_id: str,
        *,
        payload: dict[str, Any] | None = None,
        max_pages: int = 10,
        max_rows: int | None = None,
        page_size: int | None = None,
        start_cursor: str = "0",
        start_offset: int | None = None,
        start_page_number: int | None = None,
        continuation: ContinuationState | None = None,
        sync_generation: int = 1,
        scope_digest: str = "",
        dedup_memory_cap: int = 20_000,
        extra_headers: dict[str, str] | None = None,
        validation_mode: ContractValidationMode = ContractValidationMode.PERMISSIVE_OBSERVATION,
        require_complete: bool = False,
    ) -> AsyncIterator[StreamPage]:
        """Asynchronously stream StreamPage frames with bounded memory and safe cancellation."""
        self._assert_open()
        req = ReadRequest(
            operation_id=operation_id,
            payload=dict(payload or {}) if payload is not None else {},
            max_pages=max_pages,
            max_rows=max_rows,
            page_size=page_size,
            start_cursor=start_cursor,
            start_offset=start_offset,
            start_page_number=start_page_number,
            continuation=continuation,
            sync_generation=sync_generation,
            scope_digest=scope_digest,
            dedup_memory_cap=dedup_memory_cap,
            extra_headers=dict(extra_headers or {}),
            validation_mode=validation_mode,
            require_complete=require_complete,
        )
        ctx = prepare_read_stage(
            req,
            registry=self.registry,
            config=self.config,
            policy=self.policy,
            has_mock_transport=self._has_mock_transport,
            retain_history=False,
        )
        op = ctx.operation
        self.last_stream_pagination = None
        self.last_stream_metadata = None
        completed_naturally = False
        error_raised = False
        try:
            page_idx = 0
            while True:
                body, page_hdrs = ctx.tracker.build_page_request()
                headers = {**ctx.base_headers, **page_hdrs}
                resp, retries = await self._transport.send(
                    operation_id=op.id,
                    method=op.http_method,
                    path=op.path,
                    headers=headers,
                    json_body=body,
                    risk=op.risk,
                    retry_safety_note=op.retry_safety,
                    quota_manager=self.quota_manager,
                )
                cont, norm_rows, raw_rows = process_read_page_stage(
                    ctx,
                    response=resp,
                    retries_used=retries,
                    request_body=body,
                    config=self.config,
                    policy=self.policy,
                    quota_manager=self.quota_manager,
                )
                page_idx += 1
                assert ctx.last_org_outcome is not None
                yield StreamPage(
                    page_index=page_idx,
                    rows=norm_rows,
                    raw_rows=raw_rows,
                    pagination=ctx.tracker.build_result(),
                    quota=ctx.last_quota,
                    org_scope=ctx.last_org_outcome,
                )
                if not cont:
                    completed_naturally = True
                    break
        except (asyncio.CancelledError, BaseException):
            error_raised = True
            raise
        finally:
            if not error_raised:
                pag, meta, _, _ = finalize_stream_telemetry(
                    ctx,
                    registry=self.registry,
                    config=self.config,
                    recorder=self.evidence_recorder,
                    enforce_completion=completed_naturally,
                )
                self.last_stream_pagination = pag
                self.last_stream_metadata = meta
            else:
                ctx.tracker.close()

    async def iter_read_pages(
        self,
        operation_id: str,
        *,
        payload: dict[str, Any] | None = None,
        max_pages: int = 10,
        max_rows: int | None = None,
        page_size: int | None = None,
        start_cursor: str = "0",
        start_offset: int | None = None,
        start_page_number: int | None = None,
        continuation: ContinuationState | None = None,
        sync_generation: int = 1,
        scope_digest: str = "",
        dedup_memory_cap: int = 20_000,
        extra_headers: dict[str, str] | None = None,
        validation_mode: ContractValidationMode = ContractValidationMode.PERMISSIVE_OBSERVATION,
        require_complete: bool = False,
    ) -> AsyncIterator[tuple[dict[str, Any], ...]]:
        """Yield normalized page row tuples asynchronously with bounded memory."""
        async for page in self.stream_read_pages(
            operation_id,
            payload=payload,
            max_pages=max_pages,
            max_rows=max_rows,
            page_size=page_size,
            start_cursor=start_cursor,
            start_offset=start_offset,
            start_page_number=start_page_number,
            continuation=continuation,
            sync_generation=sync_generation,
            scope_digest=scope_digest,
            dedup_memory_cap=dedup_memory_cap,
            extra_headers=extra_headers,
            validation_mode=validation_mode,
            require_complete=require_complete,
        ):
            yield page.rows

    async def iter_read_rows(
        self,
        operation_id: str,
        *,
        payload: dict[str, Any] | None = None,
        max_pages: int = 10,
        max_rows: int | None = None,
        page_size: int | None = None,
        start_cursor: str = "0",
        start_offset: int | None = None,
        start_page_number: int | None = None,
        continuation: ContinuationState | None = None,
        sync_generation: int = 1,
        scope_digest: str = "",
        dedup_memory_cap: int = 20_000,
        extra_headers: dict[str, str] | None = None,
        validation_mode: ContractValidationMode = ContractValidationMode.PERMISSIVE_OBSERVATION,
        require_complete: bool = False,
    ) -> AsyncIterator[dict[str, Any]]:
        """Stream normalized rows asynchronously with bounded memory."""
        async for page_rows in self.iter_read_pages(
            operation_id,
            payload=payload,
            max_pages=max_pages,
            max_rows=max_rows,
            page_size=page_size,
            start_cursor=start_cursor,
            start_offset=start_offset,
            start_page_number=start_page_number,
            continuation=continuation,
            sync_generation=sync_generation,
            scope_digest=scope_digest,
            dedup_memory_cap=dedup_memory_cap,
            extra_headers=extra_headers,
            validation_mode=validation_mode,
            require_complete=require_complete,
        ):
            for row in page_rows:
                yield row

    async def execute_read(
        self,
        operation_id: str,
        *,
        payload: dict[str, Any],
        max_pages: int = 10,
        max_rows: int | None = None,
        page_size: int | None = None,
        start_cursor: str = "0",
        start_offset: int | None = None,
        start_page_number: int | None = None,
        continuation: ContinuationState | None = None,
        sync_generation: int = 1,
        scope_digest: str = "",
        dedup_memory_cap: int = 20_000,
        extra_headers: dict[str, str] | None = None,
        validation_mode: ContractValidationMode = ContractValidationMode.PERMISSIVE_OBSERVATION,
        require_complete: bool = False,
    ) -> ReadResult:
        """Execute a bounded read operation asynchronously through the shared pipeline."""
        self._assert_open()
        req = ReadRequest(
            operation_id=operation_id,
            payload=payload,
            max_pages=max_pages,
            max_rows=max_rows,
            page_size=page_size,
            start_cursor=start_cursor,
            start_offset=start_offset,
            start_page_number=start_page_number,
            continuation=continuation,
            sync_generation=sync_generation,
            scope_digest=scope_digest,
            dedup_memory_cap=dedup_memory_cap,
            extra_headers=dict(extra_headers or {}),
            validation_mode=validation_mode,
            require_complete=require_complete,
        )
        ctx = prepare_read_stage(
            req,
            registry=self.registry,
            config=self.config,
            policy=self.policy,
            has_mock_transport=self._has_mock_transport,
            retain_history=True,
        )
        op = ctx.operation
        try:
            while True:
                body, page_hdrs = ctx.tracker.build_page_request()
                headers = {**ctx.base_headers, **page_hdrs}
                resp, retries = await self._transport.send(
                    operation_id=op.id,
                    method=op.http_method,
                    path=op.path,
                    headers=headers,
                    json_body=body,
                    risk=op.risk,
                    retry_safety_note=op.retry_safety,
                    quota_manager=self.quota_manager,
                )
                cont, _, _ = process_read_page_stage(
                    ctx,
                    response=resp,
                    retries_used=retries,
                    request_body=body,
                    config=self.config,
                    policy=self.policy,
                    quota_manager=self.quota_manager,
                )
                if not cont:
                    break
            return finalize_read_result(
                ctx,
                registry=self.registry,
                config=self.config,
                recorder=self.evidence_recorder,
            )
        except BaseException:
            ctx.tracker.close()
            raise

    def prepare_write(
        self,
        operation_id: str,
        *,
        payload: dict[str, Any] | list[Any],
        actor: str = "sdk-operator",
    ) -> WritePreparation:
        """Locally validate & bind write/destructive payloads without network execution."""
        return prepare_write_local(
            operation_id,
            payload=payload,
            actor=actor,
            registry=self.registry,
            config=self.config,
            policy=self.policy,
        )

    async def execute_write(self, operation_id: str, *, payload: Any = None) -> Any:
        """Blocked fail-closed entrypoint for mutation execution in Phase 2."""
        op = self.registry.get(operation_id)
        if op.risk == OperationRisk.READ:
            raise OperationUnavailableError(
                f"Operation '{operation_id}' is a read; call execute_read()",
                operation_id=operation_id,
            )
        self.policy.assert_write_execution_blocked(op)
