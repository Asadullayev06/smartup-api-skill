# SmartUp API Skill & Integration Toolkit

[![CI](https://github.com/Asadullayev06/smartup-api-skill/actions/workflows/ci.yml/badge.svg)](https://github.com/Asadullayev06/smartup-api-skill/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB.svg)](pyproject.toml)

Open-source **SmartUp API** knowledge base, portable [Agent Skills](https://agentskills.io/specification) package, Python SDK foundation, and verification toolkit for AI agents and business automation systems.

> [!IMPORTANT]
> **Independence Disclaimer:** This is an independent, community-maintained open-source project. It is **not** officially affiliated with, endorsed by, or maintained by SmartUp, Smartup Holding Limited, or Green White Solutions. The MIT License applies strictly to original code, schemas, synthetic fixtures, and original technical documentation authored in this repository; official SmartUp documentation and trademarks remain the property of their respective owners.

> [!WARNING]
> **Development Status (`v0.2.0-alpha` — Phase 0.1 Complete):** All `97` officially documented endpoints and `1` confirmed unsupported candidate are cataloged offline with `enabled: false` and `live_verified: false`. **Do not use this release for live production calls or mutations.** Live transport, read verification, and approval-gated write execution are scheduled for Phases 2–4.

---

## Project Purpose

SmartUp integrations frequently break on undocumented operational nuances: every endpoint uses HTTP `POST` (including reads), business errors can arrive with HTTP `200`, head-organization sessions silently ignore certain filters, export histories clamp silently to company limits, and `api.smartup.online` retires on **December 19, 2026**.

This project solves that by combining:
1. A portable **`SKILL.md` Agent Skill** using progressive disclosure for Antigravity, Claude Code, OpenAI Codex, Cursor, Gemini CLI, Hermes Agent, and compatible agents.
2. A **machine-readable API catalog** (`catalog/catalog.json`) validated by JSON Schema + Pydantic v2.
3. **Programmatic security and governance controls** (`src/smartup/`) enforcing read-only defaults, host allowlists, secret redaction, prompt-injection resistance, and evidence-gated operation activation.

## Supported Capabilities (Phase 0.1)

| Capability | Status | Notes |
| --- | --- | --- |
| Portable Agent Skill (`skills/smartup-api/`) | **Available** | Agent Skills spec compliant, progressive disclosure, offline validator & shape comparison |
| Machine-readable catalog (`catalog/catalog.json`) | **Available** | `97` officially documented endpoints + `1` confirmed unsupported candidate (`staff_export`), all `enabled: false` |
| Catalog & lifecycle governance validator | **Available** | JSON Schema + Pydantic + programmatic gate preventing status-only promotion |
| Security primitives (`src/smartup/security.py`) | **Available** | Strict HTTPS host allowlist, redirect checks, credential redaction, untrusted-data framing, write-approval tokens |
| Migration shape comparison (`src/smartup/migration.py`) | **Available** | Compares sanitized read captures offline; detects HTTP 200 errors and import envelopes |
| Phase 0.2 read-only verification harness (`tools/verify_reads.py`) | **Available** | Supports `SMARTUP_AUTH_MODE=proxy` (`SMARTUP_API_AUTH`), `F01`–`F10` mitigations, and `54`-read matrix |
| Live HTTP client, CLI, & MCP server | **Planned (Phases 2–5)** | Intentionally omitted until live compatibility & sandbox verification |

## Installation

### Python Development Environment (`uv` + Python 3.12+)

```bash
git clone https://github.com/Asadullayev06/smartup-api-skill.git
cd smartup-api-skill
uv sync --extra dev
uv run pytest
```

Using standard `pip`:

```bash
python -m venv .venv
# Activate .venv, then:
pip install -e ".[dev]"
pytest
```

### AI Agent Skill Installation

Copy `skills/smartup-api/` into your agent's skill directory:

- **Google Antigravity / Project-local agents:** `<workspace>/.agents/skills/smartup-api/`
- **Claude Code:** `~/.claude/skills/smartup-api/` or `<project>/.claude/skills/smartup-api/`
- **OpenAI Codex:** `~/.codex/skills/smartup-api/`
- **Cursor:** `<project>/.cursor/skills/smartup-api/`
- **Gemini CLI / Hermes Agent:** Point skill discovery to `skills/smartup-api/SKILL.md`

Validate the standalone skill package at any time:

```bash
python skills/smartup-api/scripts/validate_catalog.py skills/smartup-api/assets/catalog.json
```

## Architecture Overview

```text
smartup-api-skill/
├── catalog/               # Canonical 98-record catalog, migration, MCP & coverage JSON
├── schemas/               # Draft 2020-12 JSON Schemas for canonical & skill catalogs
├── skills/smartup-api/    # Portable Agent Skill (SKILL.md, references/, assets/, scripts/)
├── src/smartup/           # Core Pydantic models, catalog validator, security, migration helpers
├── docs/                  # Canonical English technical docs + i18n layout (ru/uz planned)
├── examples/synthetic/    # Synthetic JSON fixtures (no real tenant data or credentials)
├── tests/                 # Unit, contract, security, opt-in integration, & multilingual evals
└── tools/                 # Skill asset sync check, doc link validator, secret scanner
```

See [docs/en/architecture.md](docs/en/architecture.md) for component boundaries and design rationale.

## API Coverage Statistics

Reconciled against [api.greenwhite.uz](https://api.greenwhite.uz/) (release `21.09.2026`) and `ASPanferov/smartup-mcp` (`57cc948028f7bac7721fd13abd239db87e197605`):

| Metric | Count | Status |
| --- | ---: | --- |
| Officially documented endpoints | **97** | `officially_documented` (`enabled: false`) |
| Read operations (`$export`, `$list`, `:export`, etc.) | **54** | All use HTTP `POST` |
| Write operations (`$import`, `$attach_*`, etc.) | **35** | Disabled pending sandbox + approval verification |
| Destructive operations (`$change_status`, `writeoff$import`, etc.) | **8** | Disabled pending highest safeguards |
| Confirmed unsupported candidates (`staff$export`) | **1** | `unsupported` (HTTP `404` observed; absent in official docs) |
| Live-verified operations | **0** | Blocked pending authorized sandbox/read credentials |

See [catalog/coverage_matrix.json](catalog/coverage_matrix.json) and [docs/en/api-inventory.md](docs/en/api-inventory.md) for module-level breakdowns and documented gaps (no public REST endpoints for Tasks, generic attachments, Easy Reports, or user/role permissions CRUD).

## Verification Status Lifecycle

Every operation tracks `verification_status` separately from `verification_evidence[]`:

1. `discovered` — observed in third-party or exploratory sources (`enabled: false`).
2. `officially_documented` — reconciled against official SmartUp documentation (`enabled: false`).
3. `mock-tested` — verified offline against synthetic fixtures (`enabled: false`).
4. `live_read_tested` / `sandbox_write_tested` — verified against an authorized live read or isolated sandbox write environment with recorded evidence.
5. `production-observed` — verified in authorized production operation.
6. `deprecated` / `unsupported` — retired or confirmed absent.

**Governance invariant:** Changing `verification_status` alone never enables an operation. Activation requires `official_verified: true`, `live_verified: true`, passing runtime `verification_evidence[]`, and (for writes) `approval_required`, `sandbox_verified`, and `readback_verified`.

## Security Model

- **Read-only by default** (`allow_writes=False`).
- **Strict host allowlist:** Only `https://app-api.smartup.online` by default; `http://`, retired hosts (`api.smartup.online`, `smartup.online`), embedded URL credentials, and credential-bearing redirects are blocked programmatically.
- **Branch & tenant isolation:** Explicit tenant and `filial_code` context enforced in code.
- **Write approval binding:** Writes require a single-use `WriteApprovalToken` bound to SHA-256 payload hash, operation ID, tenant, branch, environment, actor, and expiry.
- **Prompt injection & secret protection:** Error/log strings are redacted; API payloads are wrapped with untrusted-data framing and tag filtering.

See [SECURITY.md](SECURITY.md) and [docs/en/security-model.md](docs/en/security-model.md).

## Testing Instructions

All Phase 0.1 offline tests use synthetic fixtures and never contact SmartUp servers:

```bash
uv run pytest
uv run ruff check .
uv run mypy
python tools/sync_skill_assets.py --check
python tools/check_docs.py
python tools/secret_scan.py
```

Opt-in live integration tests in `tests/integration/` remain skipped unless `SMARTUP_LIVE_TESTS=1` and authorized credentials are explicitly supplied. Never run write tests against production.

## Migration Information (`2026-12-19`)

- **New host:** `https://app-api.smartup.online` (resolves to `116.202.183.98`, TLSv1.3)
- **Retired hosts:** `api.smartup.online` (already `NXDOMAIN` as of `2026-12-14`) and `smartup.online` (scheduled retirement `2026-12-19`, release window `23:00–02:00`).
- **Details & cutover plan:** [docs/en/migration-2026.md](docs/en/migration-2026.md) and [catalog/migration.json](catalog/migration.json).

## Contribution & Roadmap

- Contributions must follow [CONTRIBUTING.md](CONTRIBUTING.md) and include source evidence, reproducible validation, and synthetic fixtures (no customer data or secrets).
- Project roadmap (Phases `0.1` through `8`): [ROADMAP.md](ROADMAP.md).
- Canonical documentation language is **English**; planned Russian (`ru`) and Uzbek (`uz`) translations follow [docs/i18n/README.md](docs/i18n/README.md).

## Official Sources

- Official SmartUp API Documentation: [https://api.greenwhite.uz/](https://api.greenwhite.uz/)
- Official SmartUp MCP Connector: [https://mcp.greenwhite.uz/](https://mcp.greenwhite.uz/)
- SmartUp Platform Integrations: [https://www.smartup24.com/en/platform/integrations/](https://www.smartup24.com/en/platform/integrations/)
- Official Migration Announcement: [https://t.me/smartupRU/1488](https://t.me/smartupRU/1488)
- Agent Skills Specification: [https://agentskills.io/specification](https://agentskills.io/specification)
