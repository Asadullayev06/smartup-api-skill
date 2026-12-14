# Roadmap

This project follows a phased, verification-gated delivery plan. Later phases are intentionally **not** implemented until preceding gates pass.

| Phase | Scope | Status | Exit Gate |
| --- | --- | --- | --- |
| **Phase 0.1** | Complete API discovery, official docs & MCP investigation, repo/CI/schema initialization, offline test suite | **Complete (`v0.2.0-alpha`)** | 97 official endpoints + 1 unsupported candidate cataloged; all offline tests, security checks, and CI gates passing |
| **Phase 0.2** | API migration compatibility validation (`smartup.online` vs `app-api.smartup.online`, `F01`–`F10`, 54-read harness) | **In Progress (Harness ready; live run blocked on unset env/network secret)** | Authorized read-only parity results before/after Dec 19, 2026 cutover |
| **Phase 1** | Comprehensive API knowledge base & full per-endpoint JSON Schemas | Planned | Field-level JSON schemas and synthetic fixtures for every documented module |
| **Phase 2** | Core Python SDK, auth, TLS/redirect guardrails, quota tracking, & retry-safe transport | Planned | `httpx` transport, `limits` quota budgeter, redaction, and full unit/contract tests |
| **Phase 3** | Verified read operations (`$export`, `$list`, `:export`, `v3`) | Planned | Authorized live read verification records in `verification_evidence[]` |
| **Phase 4** | Verified write operations & approval engine (`WriteApprovalToken`, preview, read-back, reconciliation) | Planned | Isolated sandbox write + read-back + failure reconciliation tests |
| **Phase 5** | CLI (`smartup`) & complementary MCP server | Planned | Read-only-by-default CLI & MCP tools complementing `mcp.greenwhite.uz` |
| **Phase 6** | Expanded AI evaluations & cross-platform compatibility (Antigravity, Claude Code, Codex, Cursor, Gemini CLI, Hermes) | Planned | Multilingual (EN/RU/UZ) eval pass targets across agent hosts |
| **Phase 7** | Documentation website (`mkdocs`/static) & public stable release (`v1.0.0`) | Planned | Multilingual docs (`en`, `ru`, `uz`), full verified coverage matrix |
| **Phase 8** | Automated API change detection & community maintenance | Planned | Scheduled diff monitor against official changelog/docs + community governance |
