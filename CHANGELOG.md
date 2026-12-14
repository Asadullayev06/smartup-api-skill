# Changelog

All notable changes to this project will be documented in this file.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and Semantic Versioning prerelease tags.

## [0.4.0-alpha] - Phase 1 (Knowledge Intelligence & Developer Experience)

### Added & Improved
- **SmartUp Application Knowledge Base (`docs/en/user-guide/`, `skills/smartup-api/references/business-workflows.md`):** Added source-attributed guides across `SFA`, `DMS`, `FIN`, `B2B Marketplace`, `POS`, organizations/branches/rooms/warehouses, products/UOM/categories, orders/O2C lifecycle, procurement, movements/stocktaking/write-offs, pricing/promos, customers, contracts, finance/debt, returns, logistics, merchandising, roles/security, mobile offline sync (`REJECT -> OWNER -> FIX -> REPLAY`), reporting, and common errors.
- **Offline Multilingual API Discovery (`src/smartup/discovery.py`, `skills/smartup-api/scripts/search_api.py`, `skills/smartup-api/assets/operation_index.json`, `skills/smartup-api/references/modules/`):** Added stdlib-only offline discovery supporting EN/RU/UZ synonyms, filtering by module/risk/generation, related-op lookup, and generated progressive-disclosure module summaries without duplicating field trees.
- **Offline Multi-Language Codegen (`src/smartup/codegen.py`, `tools/generate_snippet.py`):** Added generators for `Python`, `JavaScript`, `TypeScript`, and `cURL` enforcing HTTPS, TLS, no redirects, timeouts, `project_code` headers, `HTTP 200` app-error checks, pagination, quota stops, `Decimal` handling, credential redaction, and disabled write execution.
- **Integration Recipes & Live Clearance Architecture (`docs/en/recipes/`, `docs/en/live-verification-architecture.md`):** Authored `14` engineering recipes strictly bound to canonical catalog IDs and documented post-suspension operational clearance architecture + `v2_order_list` multi-filial isolation taxonomy.
- **Three Mock-Backed Reference Applications (`src/smartup/apps/`):** Built and tested `ApiExplorerApp`, `PriceMonitorApp` (SQLite + `Decimal` delta alerts), and `PostgresSyncSimulator` (PostgreSQL DDL + transactional staging/idempotent upserts/checkpoints/reconciliation + fail-closed branch isolation).
- **Contract Disambiguation (`tools/reconcile_catalog.py`, `catalog/catalog.json`):** Normalized `[]` array notation and added example-grounded container scoping, reducing `ambiguous_leaf_match_uncertain` fields from `258` -> `149` (zero ambiguities across prioritized master-data operations) while strictly preserving all `2,136` `unknown` response-presence fields.
- **Multilingual AI Evaluation Benchmark (`tests/evaluations/eval_cases.yaml`, `src/smartup/evals.py`, `tools/run_eval_benchmark.py`):** Expanded benchmark to `168` balanced EN/RU/UZ cases (`56`/`56`/`56`) across `10` categories (`live_model_evals_executed: false` transparently preserved).
- **Onboarding, Website Structure & Indexing (`docs/en/platforms.md`, `docs/en/developer-quickstart.md`, `docs/en/api-index.md`, `docs/ru/`, `docs/uz/`, `mkdocs.yml`):** Added verified platform install guidance, `5` persona quickstarts, `98`-row searchable index, and static-site EN/RU/UZ structure aligned to `v0.4.0-alpha` (`0.4.0a1`).

## [0.3.0-alpha] - Phase 0.3 (Final Foundation Acceptance & Public Alpha Preparation)

### Added, Hardened & Fixed
- **F31 (`src/smartup/read_verifier.py`, `.github/workflows/ci.yml`):** Replaced Unix-only `fcntl` with cross-platform stdlib SQLite `BEGIN IMMEDIATE` incident locking, enforced `0o600` POSIX permissions and corrupt-state fail-closed loading, and added an OS CI matrix (`ubuntu-latest`, `windows-latest`, `macos-latest`) testing both source checkouts and clean installed wheels.
- **F32 (`src/smartup/auth.py`, `src/smartup/read_verifier.py`, `tools/verify_reads.py`):** Separated local incident state from `LiveAuthorizationBoundary` / signed `LiveVerificationAuthorization` bound to environment, API origin, and `filial_id`, added `SharedIncidentStateStore`, prevented path-override bypasses and CLI boolean clearing, and disabled default live execution in `v0.3.0-alpha`.
- **F33 (`src/smartup/evidence.py`, `catalog/verification_evidence.json`, `tools/verify_reads.py`):** Separated execution-time contract hashes from subsequent offline catalog revalidation, stopped using file `mtime` as authoritative execution time, preserved all `54` Phase 0.2.1 captures as `historical_unbound` (`executed_at="unrecorded_historical"`), and blocked unbound observations from enabling execution.
- **F34 (`src/smartup/security.py`):** Fixed `assert_operation_allowed()` to require `allow_writes AND write_transport_enabled`, `TrustedApprovalBoundary`, `TrustedEvidenceAuthority`, and every bound field (`project_code`, `filial_id`, `contract_hash`, `http_method`, `path`, `nonce`) without optional bypasses; write transport remains disabled.
- **F35 (`src/smartup/auth.py`, `src/smartup/contracts.py`, `src/smartup/read_verifier.py`, `tools/verify_reads.py`):** Verified and resolved all `11` PR `#1` CodeRabbit threads (URL credential stripping, Basic Auth password preservation, float quota extraction, non-fabricated HTTP `429` quota, scalar/required `limits` envelope checks, `--ops nargs='+'`) with dedicated regression tests.
- **F36 (`src/smartup/evidence.py`, `src/smartup/catalog.py`, `src/smartup/security.py`):** Added HMAC-signed `TrustedEvidenceAuthority`, failed closed on missing `review_status`, cross-operation IDs, unknown org scope on org-sensitive ops, and `production-observed` replacing `sandbox-write-test`, and disabled runtime activation (`ALPHA_RUNTIME_ACTIVATION_ENABLED = False`).
- **F37 (`tools/reconcile_catalog.py`, `catalog/catalog.json`, `NOTICE`, `docs/en/licensing-and-provenance.md`):** Removed verbatim HTML-stripped vendor prose from `FieldSummary.notes`, marked `258` ambiguous-leaf/parent-mismatched fields as `uncertain` instead of guessing wrong table rows, and added explicit licensing attribution boundaries.
- **Usability (`skills/smartup-api/references/quickstart.md`, `README.md`):** Added a 7-step offline quick-start guide and conservative AI platform compatibility matrix.

## [0.3.0-alpha] - Phase 0.2.2 (Organization Isolation, Contract Accuracy & Hardening)

### Added & Changed
- **F21 (`src/smartup/read_verifier.py`, `tools/verify_reads.py`, `docs/en/org-isolation-and-suspension.md`):** Implemented fail-closed persistent organization-scope incident lock with `fcntl.flock` concurrency safety, blocking subsequent runs and separate processes until explicit authorized operator clearance (`--clear-incident --confirm-isolation`); documented private admin checklist.
- **F22 (`src/smartup/read_verifier.py`):** Separated verification into `10` independent dimensions (`authentication`, `http_transport`, `response_envelope`, `sampled_field_validation`, `request_contract`, `response_contract_completeness`, `organization_scope`, `pagination_completeness`, `business_semantics`, `permissions`) and distinguished `company_global_reference` vs `multi_filial_company_stream` vs `org_scoped` endpoints.
- **F23–F25 (`src/smartup/models.py`, `src/smartup/contracts.py`, `tools/reconcile_catalog.py`, `catalog/catalog.json`):** Reacquired official `21.09.2026` portal structures cleanly outside git and rebuilt all `97` official contracts from exact JSON trees + parameter tables (`1,413` request fields, `2,381` response fields), preserving `WireTypeSpec`, `Decimal` precision, leading-zero identifier strings, and `2,136` explicit `unknown` response presence requirements without blanket `numeric_string` or `optional` conversions.
- **F26 (`src/smartup/evidence.py`, `catalog/verification_evidence.json`):** Added structured canonical evidence ingestion reconciling `54` sanitized captures and `44` unavailable operations, explicitly distinguishing local SHA-256 digest integrity from trusted operator-reviewed authenticity.
- **F27–F28 (`src/smartup/security.py`, `src/smartup/catalog.py`):** Extended `WriteApprovalToken` with full execution context (`api_origin`, `project_code`, `filial_id`, `contract_hash`, `http_method`, `path`, `nonce`), removed `is_write_confirmed=True` defaults, added `prepare_write_approval` / `TrustedApprovalBoundary` / durable revocation, and enforced `validate_operation_activation()` inside `assert_operation_allowed()`.
- **F29 (`tests/contract/test_independent_contracts.py`, `catalog/coverage_matrix.json`):** Split contract verification into `6` independent test classes, audited `product_photo_import` with its top-level array request contract, and added safe test specifications for all `46` non-row-verified reads in `catalog/read_verification_matrix.json`.
- **F30 (`pyproject.toml`, `uv.lock`, `src/smartup/__init__.py`, `SKILL.md`, `README.md`, `docs/en/release-v0.3.0-alpha.md`):** Unified prerelease versioning to `v0.3.0-alpha` (`0.3.0a1` PEP 440) and prepared build & checksum artifacts pending manual approval.

## [0.2.1-alpha] - Phase 0.2.1 (Live Read Harness & F01–F20 Remediation)

### Added
- Remediated all `F01`–`F20` review findings and separated API discrepancies into `API-D01`–`API-D11` in `catalog/findings.json` and `docs/en/contract-discrepancies.md`.
- Upgraded `catalog/catalog.json` and `schemas/catalog.schema.json` with hierarchical nested request/response schemas (`F07`) and schema-valid synthetic fixtures (`F08`) for all `97` official operations, plus `src/smartup/contracts.py` recursive validation (`F13`).
- Added `src/smartup/resources.py` and `src/smartup/_data/` packaged resources for wheel-safe loading (`F06`).
- Added `MigrationDiagnosticPolicy` (`F02`), actor-bound HMAC `ApprovalAuthority` (`F03`/`F04`), SQLite durable `ApprovalRegistry` (`F04`), and contract-bound evidence digests (`F05`) in `src/smartup/security.py` and `src/smartup/catalog.py`.
- Added `compare_captures_semantic()` (`F10`) in `src/smartup/migration.py` and `skills/smartup-api/scripts/compare_shapes.py`.
- Overhauled `src/smartup/read_verifier.py` and `tools/verify_reads.py` with `BOUNDED_PROBE_REGISTRY` (`F14`), org-scope leak/mismatch detection (`F15`), library-level opt-in guards (`F16`), sanitized `ErrorClassification` reporting (`F17`), unsafe-condition halts (`F18`), `doc_example` `project_code` default (`F19`), strict exit codes (`F12`), and Antigravity Basic Auth proxy support (`F20`).
- Expanded ecosystem documentation (`skills/smartup-api/SKILL.md`, `business-workflows.md`, `integration-blueprints.md`, `README.md`, `docs/en/architecture.md`, `ROADMAP.md`) with intent routing, progressive disclosure, offline knowledge utility, and blueprints for PostgreSQL sync, price bots, inventory dashboards, sales analytics, and order management apps.
- Reconciled live sandbox read verification results across all `54` documented reads on `https://app-api.smartup.online` in `catalog/read_verification_matrix.json` (`8` passed full contract, `32` inconclusive empty-window, `11` blocked, `3` failed).

## [0.2.0-alpha] - 2026-12-14

### Added
- Initialized full open-source repository structure (`catalog/`, `schemas/`, `skills/smartup-api/`, `src/smartup/`, `docs/`, `examples/`, `tests/`, `tools/`, `.github/`).
- Added Draft 2020-12 JSON Schemas (`schemas/catalog.schema.json`, `schemas/skill_catalog.schema.json`) and strict Pydantic v2 models (`src/smartup/models.py`).
- Reconciled `catalog/catalog.json` against official SmartUp API documentation (`21.09.2026`): `97` officially documented operations (`54` read, `35` write, `8` destructive) plus `1` confirmed unsupported third-party candidate (`staff_export`). All operations remain `enabled: false` pending live verification.
- Added structured migration analysis (`catalog/migration.json`, `docs/en/migration-2026.md`) and official MCP connector investigation (`catalog/mcp_official.json`, `docs/en/mcp-connector-analysis.md`).
- Added programmatic security controls (`src/smartup/security.py`): HTTPS host allowlist, retired-host blocking, redirect checks, secret redaction, prompt-injection payload framing, and single-use bound `WriteApprovalToken`.
- Added offline test suite covering unit, synthetic contract, security, opt-in integration skip gates, and EN/RU/UZ AI agent evaluations.
- Added GitHub Actions CI workflow, issue templates, PR template, security policy, contributing guide, roadmap, and MIT license.

### Fixed
- Fixed UTF-8 file reading in offline shape comparison and validation scripts on Windows.
- Fixed governance loophole in `0.1.0`/`0.2.0-alpha` starter validator so manually altering `verification_status` without runtime `verification_evidence` can no longer pass validation for enabled operations.
- Corrected `price_type$export` documented envelope expectation from `{price_type[]}` (third-party assumption) to `{count, data}` per official documentation.
