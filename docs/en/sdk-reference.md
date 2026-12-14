# SmartUp Python SDK Architecture & API Reference (`v0.5.0-alpha`)

This document defines the public vs internal boundaries and full interface inventory of `smartup.sdk`.

> [!IMPORTANT]
> **Live & Write Execution Status:** All `97` documented operations (`54` reads, `35` writes, `8` destructive) plus `staff_export` remain `enabled: false`. Live network execution and mutations remain disabled in Phase 2 (`ORG-INC-FD98750B16B3`). Mock executions produce `evidence_classification="mock_observation"` and never promote live verification flags.

---

## Public vs Internal Architecture

| Layer | Module | Public Exports | Responsibility |
| --- | --- | --- | --- |
| Public Clients | `smartup.sdk.client` | `SmartUpClient`, `AsyncSmartUpClient` | Context managers, `from_fixture`, `from_mock`, `execute_read`, `iter_read_pages`, `iter_read_rows`, `prepare_write`, `execute_write` |
| Domain Modules | `smartup.sdk.modules` | `build_sdk_coverage_matrix` (and client properties `.products`, `.prices`, `.warehouses`, `.customers`, `.sales`, `.finance`, `.logistics`, `.references`, `.merchandising`) | Ergonomic typed read & write-preparation wrappers |
| Configuration & Auth | `smartup.sdk.config` | `SmartUpConfig`, `OrganizationContext`, `ExecutionMode`, `CredentialProvider`, `MockCredentialProvider`, `BasicAuthProvider`, `AntigravityProxyAuthProvider`, `resolve_credential_provider_from_env` | Origin-bound credential separation, redacted repr, live isolation guards |
| Operation Registry | `smartup.sdk.registry` | `OperationRegistry`, `OperationLifecycleSummary` | Authoritative `catalog.json` index by ID/path, contract hashes, lifecycle separation |
| Typed Contracts | `smartup.sdk.contracts_typed`, `smartup.sdk.generated_contracts` | `ContractValidationMode`, `FieldContractMeta`, `ParsedContractResult`, `get_request_model`, `get_response_row_model`, `validate_and_parse_request`, `validate_and_parse_response` | Permissive vs strict validation preserving `2,136` `unknown` response-presence fields verbatim |
| Transport Engine | `smartup.sdk.transport` | `SyncTransportEngine`, `AsyncTransportEngine` *(internal)* | Canonical HTTPS checks, no redirects, bounded bytes, risk-aware retries |
| Shared Pipeline | `smartup.sdk.pipeline` | `ReadRequest`, `ReadResult`, `WritePreparation` | Single 18-stage execution & write-preparation flow shared by sync/async clients |
| Pagination & Quotas | `smartup.sdk.pagination`, `smartup.sdk.quota` | `PaginationTracker`, `PaginationResult`, `PaginationCompleteness`, `iter_date_windows`, `QuotaManager`, `QuotaState`, `QuotaStatus` | All `5` pagination modes, cycle/dup detection, injectable-clock concurrency budgets |
| Policy & Isolation | `smartup.sdk.policy` | `ExecutionPolicyEngine`, `OrgScopeCheckOutcome` | Org-scope verification, incident suspension checks, disabled activation enforcement |
| Normalization | `smartup.sdk.normalization` | `normalize_decimal`, `normalize_quantity`, `normalize_identifier`, `normalize_currency_code`, `normalize_temporal`, `normalize_boolean_flag`, `normalize_status_code`, `normalize_row` | Finite `Decimal` parsing, leading-zero string preservation, strict null/empty handling |
| Errors | `smartup.sdk.errors` | `SmartUpError` + `18` typed subclasses | Sanitized structured diagnostics (`to_sanitized_dict()`) free of secrets |
| Observability | `smartup.sdk.observability` | `VerificationMetadata`, `MockEvidenceRecorder` | Contract-hashed mock telemetry prevented from becoming live evidence |
| Sync Engine | `smartup.sdk.sync_engine` | `SynchronizationEngine`, `SyncStorageAdapter`, `InMemorySyncStorage`, `SqliteSyncStorage`, `PostgresSyncStorage`, `SyncCheckpoint`, `SyncReconciliationReport`, `SyncRunOutcome` | Transactional staging, `source_manifest`, scope digests, exact reconciliation |
| Benchmarks | `smartup.sdk.benchmarks` | `run_sdk_benchmarks` | Synthetic latency, throughput, and `tracemalloc` peak memory harness |

---

## Shared 18-Stage Request & Response Pipeline

1. **Resolve operation** (`OperationRegistry.get`) — rejects unknown IDs & `staff_export`.
2. **Evaluate risk** — routes writes to `prepare_write` and blocks mutations from read transport.
3. **Apply execution policy** (`ExecutionPolicyEngine.assert_read_execution_allowed`).
4. **Verify organization context** (`OrganizationContext` + `SharedIncidentStateStore`).
5. **Resolve routing headers** (`resolve_project_code` + `CredentialProvider.get_authorization_header`).
6. **Validate request schema** (`validate_and_parse_request` hierarchically).
7. **Establish bounded parameters** (`PaginationTracker` blocking unbounded `{}` on 30-day exports).
8. **Acquire quota budget** (`QuotaManager.acquire_sync` / `acquire_async`).
9. **Prepare sanitized request metadata**.
10. **Execute through approved transport** (`SyncTransportEngine` / `AsyncTransportEngine`).
11. **Classify HTTP status** (`3xx` -> `RedirectRejectedError`, `401` -> `AuthenticationError`, `403` -> `PermissionDeniedError`, `429` -> `QuotaExceededError`, `4xx/5xx` -> `TransportError`).
12. **Detect HTTP 200 application errors** (`error`, `error_code`, non-empty `errors[]` -> `ApplicationError`).
13. **Validate response envelope** (`validate_and_parse_response`).
14. **Validate response rows** (strict or permissive observation mode).
15. **Verify organization scope** (`evaluate_response_org_scope`).
16. **Normalize wire values** (`normalize_row`).
17. **Update pagination & quota state** (`PaginationTracker.observe_page`, `QuotaManager.observe_response`).
18. **Emit structured telemetry & `ReadResult`** (`VerificationMetadata`, `MockEvidenceRecorder`).

---

## Error Hierarchy

`SmartUpError` exposes `operation_id`, `http_status`, `error_classification`, `retryable`, `details`, and `to_sanitized_dict()`:

- `ConfigurationError`
- `AuthenticationError`
- `PermissionDeniedError`
- `OperationUnavailableError`
- `RequestValidationError`
- `ResponseValidationError`
- `ApplicationError`
- `OrganizationScopeError` -> `IncidentSuspensionError`
- `QuotaExceededError`, `UnknownQuotaStateError`
- `PaginationError` -> `IncompleteExportError`
- `TransportError` -> `RequestTimeoutError`, `RedirectRejectedError`
- `ApprovalRequiredError`, `WriteExecutionDisabledError`
