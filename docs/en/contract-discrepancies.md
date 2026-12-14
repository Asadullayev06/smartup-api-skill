# SmartUp API Findings (`F01`–`F20`) & Discrepancies (`API-D01`–`API-D11`)

Tracked in machine-readable form at [../../catalog/findings.json](../../catalog/findings.json).

## Review Findings Remediation (`F01`–`F20`)

| ID | Finding | Resolution in Phase 0.2.1 |
| --- | --- | --- |
| **F01** | Functional live integration tests | `tests/integration/test_live_opt_in.py` verifies auth, envelope, and field contract and fails on blocked/inconclusive; offline CI explicitly isolates `-m "not integration"`. |
| **F02** | Separate legacy-host migration diagnostic policy | Added `MigrationDiagnosticPolicy` in `src/smartup/security.py` (opt-in, read-only, pre-cutoff `2026-12-19`, authenticated legacy reads disabled by default). |
| **F03** | Approval actor binding | `ApprovalRegistry.verify_and_consume` and `assert_operation_allowed` enforce non-empty `token.actor == actor`. |
| **F04** | Trusted approval issuance & durable replay protection | Added `ApprovalAuthority` (HMAC-SHA256) and SQLite-backed `ApprovalRegistry(storage_path=...)`. |
| **F05** | Verification evidence integrity & contract binding | `catalog.py` enforces `contract_hash`, `evidence_hash`, and `fixture_hash` on live/sandbox evidence. |
| **F06** | Installed package resource loading | Added `src/smartup/_data/` + `resources.py` (`importlib.resources`) verified via clean wheel install. |
| **F07** | Hierarchical API contracts | Extended `FieldSummary` and `catalog.schema.json` with nested `children`/`items`, `nullable`, `enum`, `format`, `precision`, and `constraints` across all `97` official ops. |
| **F08** | Schema-valid synthetic fixtures | Rebuilt and contract-validated `synthetic_request_example` / `synthetic_response_example` for all `97` official ops and `examples/synthetic/*.json`. |
| **F09** | Complete SmartUp ecosystem scope | Expanded `SKILL.md`, `README.md`, `architecture.md`, `ROADMAP.md`, and references with all 7 missions, intent routing, and 5 integration blueprints. |
| **F10** | Semantic migration data comparison | Added `compare_captures_semantic()` and upgraded `compare_shapes.py` with business-key alignment and `Decimal`/date normalization. |
| **F11** | Live smoke test must not pass on blocked auth | Separated `auth_outcome`, `envelope_valid`, `field_contract_valid`, `org_scope_confidence`, and `verification_confidence`; live test fails on blocked/inconclusive. |
| **F12** | CLI exit codes on blocked/inconclusive runs | `tools/verify_reads.py` returns `0` only when `passed > 0` with `0` failed and `0` blocked (`1`=failed, `2`=blocked, `3`=all inconclusive/skipped). |
| **F13** | Field-level response row validation | Integrated `validate_response_contract()` into `classify_read_response()` checking required fields, types, enums, dates, and nested objects/arrays. |
| **F14** | Endpoint-specific bounded probe definitions | Added `BOUNDED_PROBE_REGISTRY` covering all `54` reads; missing required bounds raise `ProbeBlockedError` pre-transport. |
| **F15** | Organizational routing & scope verification | `_assess_org_scope()` detects `multi_org_leak_detected` and `org_mismatch` without leaking raw org IDs. |
| **F16** | Library-level live opt-in & environment guards | `SmartUpRuntimeConfig.__post_init__` and `run_read_verification()` enforce sandbox, `allow_writes=False`, valid HTTPS URL, and `live_tests_enabled=True`. |
| **F17** | Remove raw server error text from publishable reports | Replaced raw error bodies/messages/exceptions with structured `ErrorClassification` codes and identifier-free metadata. |
| **F18** | Halt verification on unsafe runtime conditions | `_should_halt_run()` stops batches on `401`, `403`, access denials, `3xx`, `org_scope_mismatch`, `429`, low/unknown quota, `5xx`, and transport errors. |
| **F19** | Prefer documented `project_code` header values | Defaulted `project_code_strategy` to `"doc_example"` across library and CLI. |
| **F20** | Verify actual Antigravity proxy Basic Auth | Encoded `SMARTUP_API_AUTH_USERNAME` + `SMARTUP_API_AUTH` as standard Basic Auth and verified live proxy authentication against `app-api.smartup.online`. |

## SmartUp API Discrepancies (`API-D01`–`API-D11`)

| ID | Discrepancy | Scope | Evidence & Resolution |
| --- | --- | --- | --- |
| **API-D01** | `project_code` header vs `/b/<project>/` path mismatch (`73` doc examples list `project_code=trade` on `/b/anor/...`) | `73` endpoints | Live probes confirmed `project_code=trade` authenticates on `/b/anor/...` while `project_code=anor` (`producer`, `v2_action_export`) returns `401` on Trade accounts. |
| **API-D02** | `price_type$export` returns `{count, data}` (`count` as string) instead of `{price_type[]}` | `1` endpoint | Live probe confirmed `{count, data}` with `count` as numeric string; schema updated and live-verified. |
| **API-D03** | `product_price$export` under `/api/v2/` returns `{inventory[]}` without `data`/`meta` or `limits` | `1` endpoint | Cataloged `primary_collection_key="inventory"`, `has_limits_object=false`; bounded by `price_type_codes`. |
| **API-D04** | `17` endpoints omit the top-level `limits` object | `17` endpoints | `has_limits_object` tracked per endpoint; `tvt` merchandising endpoints return `limits.has_limit="N"` with empty quota fields. |
| **API-D05** | `5` exports silently apply a 30-day `modified_on` default window | `5` endpoints | `BOUNDED_PROBE_REGISTRY` supplies explicit 1-day bounded date filters. |
| **API-D06** | Head-organization sessions ignore filters / return multi-branch rows | `12+` endpoints | Confirmed live on `v2_order_list` (`org_mismatch` flagged by `F15` and halted by `F18`). |
| **API-D07** | External-access flag exemptions (`13` ops), restricted login lists, and role `403`s | `15+` endpoints | Live probes observed `403` on `return_reason_export` and `v2_order_v3_export`; `mr/inventory$export` returned `200` for sandbox account. |
| **API-D08** | Date format outliers (`DD/MM/YYYY`, ISO `T`, and `dd.mm.yyyy` vs `hh24:mi:ss`) | `20+` endpoints | `build_bounded_read_payload()` reads each endpoint's exact `request_schema` date format. |
| **API-D09** | HTTP `200` application errors and `Skip`-mode import omissions | All `97` | `classify_read_response()` rejects HTTP-200 error payloads and marks `0`-row reads `inconclusive`. |
| **API-D10** | Legacy host retirement (`api.smartup.online` `NXDOMAIN`, `smartup.online` retires `2026-12-19`) & `http://` redirect hazard | All `97` | Enforced HTTPS allowlist, `follow_redirects=False`, and separate `MigrationDiagnosticPolicy`. |
| **API-D11** | Oracle/Biruni numeric-string serialization and empty-string `has_limit="N"` limits | All `97` | Live probes confirmed `count`, `limits.*`, and `$list` `*_id` fields return as numeric strings (`""` when unlimited). |
