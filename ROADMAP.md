# Roadmap

This project follows a phased, verification-gated delivery plan. Later phases are intentionally **not** implemented until preceding gates pass.

| Phase | Scope | Status | Exit Gate |
| --- | --- | --- | --- |
| **Phase 0.1** | Complete API discovery, official docs & MCP investigation, repo/CI/schema initialization, offline test suite | **Complete (`v0.2.0-alpha`)** | 97 official endpoints + 1 unsupported candidate cataloged; all offline tests, security checks, and CI gates passing |
| **Phase 0.2 / 0.2.1** | Review remediation (`F01`–`F20`), hierarchical contracts, schema-valid synthetic fixtures, live `app-api.smartup.online` proxy auth & 54-read verification, ecosystem blueprints | **Complete (Live read harness & `v2` probes verified; classic/write gates remain active)** | All `F01`–`F20` remediated and tested; `API-D01`–`API-D11` documented; live proxy auth and initial `price_type` + `v2-$list` field contracts verified; legacy/write execution disabled |
| **Phase 1** | Live row-level validation of remaining classic document exports using populated sandbox records & expanded error-code taxonomy | **In Progress (Hierarchical schemas & fixtures complete for all 97 ops)** | Populated sandbox captures confirming row-level contracts across sales, warehouse, finance, and merchandising exports |
| **Phase 2** | Core Python SDK, auth, TLS/redirect guardrails, quota tracking, & retry-safe transport | Planned | `httpx` transport, `limits` quota budgeter (supporting numeric-string counters), redaction, and full unit/contract tests |
| **Phase 3** | Production-grade read connectors & PostgreSQL sync / analytics / price-bot reference implementations | Planned | Contract-bound `live_read_tested` evidence records for target read modules |
| **Phase 4** | Verified write operations & approval engine (`ApprovalAuthority`, `WriteApprovalToken`, preview, read-back, reconciliation) | Planned | Isolated sandbox write + read-back + `Skip`-mode reconciliation tests |
| **Phase 5** | CLI (`smartup`) & complementary MCP server | Planned | Read-only-by-default CLI & MCP tools complementing `mcp.greenwhite.uz` |
| **Phase 6** | Expanded AI evaluations & cross-platform compatibility (Antigravity, Claude Code, Codex, Cursor, Gemini CLI, Hermes) | Planned | Multilingual (EN/RU/UZ) eval pass targets across agent hosts, including knowledge-only usage |
| **Phase 7** | Documentation website (`mkdocs`/static) & public stable release (`v1.0.0`) | Planned | Multilingual docs (`en`, `ru`, `uz`), full verified coverage matrix |
| **Phase 8** | Automated API change detection & community maintenance | Planned | Scheduled diff monitor against official changelog/docs + community governance |
