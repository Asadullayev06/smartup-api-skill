# Roadmap

| Phase | Target Deliverable | Status |
| --- | --- | --- |
| **Phase 0.1** | Repository, catalog (`98` endpoints), Draft `2020-12` schemas, Agent Skill, security skeleton, CI | **Completed** (`v0.2.0-alpha`) |
| **Phase 0.2.1** | Hierarchical contracts (`F07`), synthetic fixtures (`F08`), read harness (`F11`–`F20`), `API-D01`–`API-D11` reconciliation, `8` historical sampled reads | **Completed** (`v0.2.1-alpha`) |
| **Phase 0.2.2–0.3** | `F21`–`F37` hardening, cross-platform SQLite locks, signed boundaries, disabled runtime writes/activation, public alpha artifacts | **Completed** (`v0.3.0-alpha`, merged PR `#1`) |
| **Phase 1** | Application knowledge base (`SFA`/`DMS`/`FIN`/`POS`), EN/RU/UZ offline discovery, `Python`/`JS`/`TS`/`cURL` codegen, `14` recipes, `3` mock-backed apps, `258 -> 149` ambiguity reduction, `192`-case eval benchmark, platform & i18n onboarding | **Completed** (`v0.4.0-alpha`, merged PR `#2`) |
| **Phase 2 / 2.1** | Reusable Python SDK (`SmartUpClient` / `AsyncSmartUpClient`, 18-stage pipeline, typed contracts, pagination, `QuotaManager`, fail-closed offline transport & `DeterministicFaultTransport`, atomic staged `v2` `SynchronizationEngine` with `v1 -> v2` migration & multi-process leases, per-row `OrganizationContext` isolation, O(1) memory `stream_read_pages`, write prep, synthetic benchmarks) | **Hardened in Review** (`v0.5.0-alpha`, mock/offline only) |
| **Phase 3** | Tenant org-isolation audit clearance (`ORG-INC-FD98750B16B3`), trusted deployment auth, full `54`-read live contract verification | **Blocked Pending Clearance** |
| **Phase 4** | Sandbox write/read-back tests for imports & state transitions (`order$import`, `cashin`, receipts) | **Planned (Writes Disabled)** |
| **Phase 5** | SmartUp Agent MCP Server (local + remote SSE/HTTP tool wrappers) | **Planned** |
| **Phase 6** | Application templates & CLI scaffolding | **Planned** |
| **Phase 7–8** | Multilingual full translations (`ru`/`uz`), community governance & `v1.0.0` GA | **Planned** |
| **Post-`v1.0.0`** | Paired actual LLM / AI agent behavioral evaluations (skill vs no-skill) — **explicitly deferred until after `v1.0.0`**; deterministic retrieval, contract, sync & security suites remain mandatory in every release | **Deferred** |
