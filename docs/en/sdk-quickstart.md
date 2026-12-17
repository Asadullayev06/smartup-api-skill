# SmartUp Python SDK Quick-Start (`v0.5.0-alpha`)

> [!WARNING]
> **Phase 2 Offline/Mock Execution Boundary:** The SmartUp Python SDK supports synchronous and asynchronous execution strictly against synthetic fixtures and explicit `httpx.MockTransport` handlers. Live SmartUp network requests and write execution remain **disabled** (`ORG-INC-FD98750B16B3` suspension active, all `98` catalog operations `enabled: false`).

---

## 1. Installation

```bash
uv sync --extra dev
# Optional PostgreSQL driver extra for PostgresSyncStorage:
uv sync --extra postgres
```

Clean wheel installation works with `pip install dist/smartup_api_skill-0.5.0a1-py3-none-any.whl` and resolves packaged catalog data via `smartup.resources`.

---

## 2. Offline Mock & Fixture Client

```python
from smartup import SmartUpClient

with SmartUpClient.from_fixture("demo") as client:
    result = client.execute_read(
        "v2_inventory_list",
        payload={"product_ids": [3001, 3002]},
    )
    print(len(result.rows), result.completed, result.verification.evidence_classification)
```

- Direct `SmartUpClient()` without a mock `transport` raises `OperationUnavailableError` — it **never** opens a live network client silently.

---

## 3. Configuration & Explicit Organization Isolation

```python
from smartup.sdk import OrganizationContext, SmartUpConfig

cfg = SmartUpConfig.for_mock(
    tenant_id="acme_dist",
    filial_id="101",
    filial_code="TASH-01",
    allowed_filial_ids={"101", "102"},
    strict_single_branch=False,
    max_requests=50,
    quota_floor=10,
)
```

`OrganizationContext` explicitly distinguishes `filial_id` from `filial_code` (never treating them as interchangeable) and redacts tenant/branch IDs from `__repr__`.

---

## 4. Generic & Typed Module Execution

```python
with SmartUpClient.from_fixture("demo", filial_id="101") as client:
    # Generic execution for any of the 54 documented reads
    res = client.execute_read("price_type", payload={"limit": 10, "offset": 0})

    # Typed module wrappers
    products = client.products.list_products({"product_ids": [3001, 3002]})
    orders = client.sales.list_orders({})
    cashins = client.finance.export_cashins({"begin_modified_on": "14.12.2026 00:00:00"})

    # Memory-bounded streaming (constant memory via BoundedDigestSet SQLite spill)
    for page in client.stream_read_pages(
        "v2_inventory_list",
        payload={},
        max_pages=50,
        dedup_memory_cap=5000,
    ):
        print(page.page_index, len(page.rows), page.org_scope.confidence.value)
```

---

## 5. Asynchronous Usage (Full 9-Module Parity)

```python
import asyncio
from smartup import AsyncSmartUpClient

async def main() -> None:
    async with AsyncSmartUpClient.from_fixture("demo") as client:
        res = await client.products.list_products({"product_ids": [3001, 3002]})
        async for row in client.sales.iter_orders({}, max_pages=3):
            print(row.get("deal_id"), row.get("total_amount"))

asyncio.run(main())
```

---

## 6. Pagination & Quota Handling

- `PaginationTracker` supports all `5` documented SmartUp modes (`cursor-headers`, `offset-limit`, `page-number`, `default-30-day-window`, `none`), binds resumable `ContinuationState` checkpoints to operation/filter/contract/scope hashes, clips `max_rows` without skipping trailing rows, detects cursor cycles and duplicate pages, and marks partial exports `completed=False`.
- `QuotaManager` parses numeric-string `limits.left_limit_quant` cleanly as `Decimal`, binds async locks per running event loop, accounts every transport retry attempt toward shared quota budgets, handles `HTTP 429` + `Retry-After` without blind retries, and raises `QuotaExceededError` / `UnknownQuotaStateError` without fabricating missing quota numbers.

---

## 7. Data Normalization & Contract Validation

- `normalize_decimal`, `normalize_quantity`, `normalize_identifier` (preserving `"007"` leading zeros), `normalize_currency_code` (never defaulting missing currency to `"UZS"`), `normalize_temporal`, and `normalize_boolean_flag`.
- `ContractValidationMode.PERMISSIVE_OBSERVATION` parses known fields into `ReadResult.rows` while isolating unexpected fields in `ReadResult.unexpected_fields`; `ContractValidationMode.STRICT_VERIFIED` fails closed on unverified or unexpected keys.

---

## 8. Synchronization Engine (`SYNC_SCHEMA_VERSION = 2`)

```python
from smartup import InMemorySyncStorage, SmartUpClient, SynchronizationEngine

with SmartUpClient.from_fixture("demo", filial_id="101") as client:
    storage = InMemorySyncStorage()
    engine = SynchronizationEngine(client=client, storage=storage)
    outcome = engine.sync_stream(
        "v2_order_list",
        snapshot_mode="full",
        entity_id_key="deal_id",
        amount_key="total_amount",
    )
    print(outcome.run_outcome, outcome.active_published_generation, outcome.reconciliation.reconciled)
```

Supports `InMemorySyncStorage`, `SqliteSyncStorage` (auto-migrating `v1 -> v2` schemas non-destructively with `sync_leases` multi-process locks), and `PostgresSyncStorage` (`pg_advisory_lock`, `POSTGRES_DDL` verified against PostgreSQL 16 in CI). Full snapshots stage into `staged_orders` and swap atomically so active target rows remain intact if staging, reconciliation, or publication fails.

---

## 9. Local Write Preparation (Writes Disabled)

```python
with SmartUpClient.from_fixture("demo", filial_id="101") as client:
    prep = client.prepare_write(
        "order_import",
        payload={"order": [{"external_id": "EXT-1", "filial_code": "101"}]},
        actor="integration-dev",
    )
    print(prep.validation_valid, prep.payload_hash, prep.write_execution_disabled)
```

Calling `client.execute_write(...)` always fails closed with `WriteExecutionDisabledError`.

---

## 10. Error Handling & Fault-Injection Testing

```python
import httpx
from smartup.sdk import (
    ApplicationError,
    DeterministicFaultTransport,
    OrganizationScopeError,
    SmartUpClient,
    SmartUpConfig,
    SmartUpError,
)

class TimeoutFault(DeterministicFaultTransport):
    def handle_request(self, request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("simulated timeout", request=request)

try:
    with SmartUpClient(config=SmartUpConfig.for_mock(), transport=TimeoutFault()) as c:
        c.execute_read("price_type", payload={})
except OrganizationScopeError as exc:
    print(exc.to_sanitized_dict())
except ApplicationError as exc:
    print(exc.error_classification, exc.http_status)
except SmartUpError as exc:
    print(exc.to_sanitized_dict())
```

Arbitrary `httpx.BaseTransport` / `httpx.HTTPTransport` / proxy configurations are rejected fail-closed in offline mode (`F-2-01`). Always test integrations using `SmartUpClient.from_mock(...)` or `DeterministicFaultTransport` / `AsyncDeterministicFaultTransport`.
