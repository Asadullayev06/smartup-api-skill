# SmartUp API Skill & Integration Toolkit

[![CI](https://github.com/Asadullayev06/smartup-api-skill/actions/workflows/ci.yml/badge.svg)](https://github.com/Asadullayev06/smartup-api-skill/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB.svg)](pyproject.toml)

Open-source **SmartUp** ecosystem knowledge base, portable [Agent Skills](https://agentskills.io/specification) package, hierarchical API catalog, Python verification toolkit, and architecture blueprints for AI agents and business automation systems.

> [!IMPORTANT]
> **Independence Disclaimer:** This is an independent, community-maintained open-source project. It is **not** officially affiliated with, endorsed by, or maintained by SmartUp, Smartup Holding Limited, or Green White Solutions. The MIT License applies strictly to original code, schemas, synthetic fixtures, and original technical documentation authored in this repository; official SmartUp documentation and trademarks remain the property of their respective owners.

> [!WARNING]
> **Development Status (`v0.2.1-alpha` — Phase 0.2.1 Live Verification & Review Remediation):** All `97` officially documented endpoints have hierarchical schemas and schema-valid synthetic fixtures, and live proxy Basic Auth + `8` v2 read endpoints (`price_type$export` + `7` `v2-$list` feeds) passed full field-level verification on `https://app-api.smartup.online`. All catalog operations remain `enabled: false` and writes remain strictly disabled pending Phase 4 sandbox write/read-back gates.

---

## Ecosystem Mission (7 Supported Capabilities)

1. **SmartUp application usage assistance** — workflows across Orders, Visits, Merchandising, Warehouse, Finance, and Marking Codes ([business-workflows.md](skills/smartup-api/references/business-workflows.md)).
2. **SmartUp business terminology & workflows** — filials, rooms, robots, price types, O2C, and P2P explanations usable **without credentials, Python, or MCP**.
3. **Existing application integration** — host migration (`2026-12-19` cutover), error-envelope handling, and numeric-string parsing.
4. **New application development** — architecture blueprints for **PostgreSQL sync**, **price monitoring bots**, **inventory dashboards**, **sales analytics**, and **order management apps** ([integration-blueprints.md](skills/smartup-api/references/integration-blueprints.md)).
5. **AI-powered business analysis** — guidance for [Official SmartUp MCP](skills/smartup-api/references/official-mcp.md) (`https://mcp.greenwhite.uz/`) and prompt-injection-safe REST framing.
6. **Authorized operational automation** — read-only defaults, bounded probes, and actor-bound HMAC write approvals (`ApprovalAuthority` + durable `ApprovalRegistry`).
7. **Troubleshooting & migration assistance** — semantic capture comparison (`compare_captures_semantic` / `compare_shapes.py`) and `API-D01`–`API-D11` quirk diagnostics.

## Implemented Components (Phase 0.2.1)

| Capability | Status | Notes |
| --- | --- | --- |
| Portable Agent Skill (`skills/smartup-api/`) | **Available** | Agent Skills spec compliant, intent routing, progressive disclosure, offline knowledge & stdlib tools |
| Hierarchical API catalog (`catalog/catalog.json`) | **Available** | `97` official endpoints with nested schemas + `97` schema-valid synthetic fixtures + `1` unsupported (`staff_export`) |
| Packaged wheel resource loader (`src/smartup/resources.py`) | **Available** | `importlib.resources` loader over `src/smartup/_data/`, verified in clean wheel installs |
| Hierarchical contract validator (`src/smartup/contracts.py`) | **Available** | Validates nested objects/arrays, date formats, enums, `numeric_string`, and row contracts |
| Security & approval engine (`src/smartup/security.py`) | **Available** | `MigrationDiagnosticPolicy` (`F02`), actor-bound HMAC `ApprovalAuthority` (`F03`/`F04`), SQLite durable replay store |
| Bounded read verifier (`src/smartup/read_verifier.py` + `tools/verify_reads.py`) | **Available** | Explicit `BOUNDED_PROBE_REGISTRY` (`F14`), org-scope leak checks (`F15`), library guards (`F16`), sanitized reports (`F17`), unsafe-condition halts (`F18`), strict exit codes (`F12`) |
| Semantic migration comparator (`src/smartup/migration.py`) | **Available** | Business-key alignment, `Decimal` & date equivalence, sanitized field-path diffs (`F10`) |
| Live Python SDK writes & MCP server | **Planned (Phases 2–5)** | Writes remain disabled until Phase 4 sandbox write & read-back verification |

## Installation

### Python Development Environment (`uv` + Python 3.12+)

```bash
git clone https://github.com/Asadullayev06/smartup-api-skill.git
cd smartup-api-skill
uv sync --extra dev
uv run pytest
```

### AI Agent Skill Installation (Zero Credentials or Python Required for Knowledge Usage)

Copy `skills/smartup-api/` into your agent's skill directory:

- **Google Antigravity / Project-local agents:** `<workspace>/.agents/skills/smartup-api/`
- **Claude Code:** `~/.claude/skills/smartup-api/` or `<project>/.claude/skills/smartup-api/`
- **OpenAI Codex:** `~/.codex/skills/smartup-api/`
- **Cursor:** `<project>/.cursor/skills/smartup-api/`
- **Gemini CLI / Hermes Agent:** Point skill discovery to `skills/smartup-api/SKILL.md`

Optional standalone stdlib checks (no external dependencies):

```bash
python skills/smartup-api/scripts/validate_catalog.py skills/smartup-api/assets/catalog.json
python skills/smartup-api/scripts/compare_shapes.py examples/synthetic/old_order_export.json examples/synthetic/new_order_export.json --key order
```

## API Coverage & Live Read Verification Summary

Reconciled against [api.greenwhite.uz](https://api.greenwhite.uz/) (release `21.09.2026`), `ASPanferov/smartup-mcp`, and Phase 0.2.1 authorized sandbox read probes on `https://app-api.smartup.online`:

| Metric | Count | Status |
| --- | ---: | --- |
| Officially documented endpoints | **97** | `54` read, `35` write, `8` destructive (all `POST`, all `enabled: false`) |
| Hierarchical field-level schemas & valid synthetic fixtures | **97 / 97** | `100%` of official operations validated offline |
| Live-verified reads (full envelope + row contract passed) | **8 / 54** | `price_type$export` + `7` `v2-$list` reference feeds |
| Live-tested reads with empty sandbox rows (`inconclusive`) | **32 / 54** | Validated HTTP `200` + envelope + `limits`, `0` rows returned |
| Blocked reads (`401`/`403` role/routing or missing bounded inputs) | **11 / 54** | `2` HTTP `403`, `1` HTTP `401` (`project_code=anor`), `8` `probe_blocked` (`F14`) |
| Failed live reads (discrepancies / timeout / `500` / org mismatch) | **3 / 54** | `v2_order_list` (`org_mismatch`), `cashin` (`ReadTimeout`), `visit:aggregated_export` (`HTTP 500`) |

See [catalog/read_verification_matrix.json](catalog/read_verification_matrix.json), [docs/en/contract-discrepancies.md](docs/en/contract-discrepancies.md), and [catalog/coverage_matrix.json](catalog/coverage_matrix.json).

## Testing Instructions

All offline tests use synthetic fixtures and never contact SmartUp servers even if credentials exist in the environment:

```bash
uv run pytest -m "not integration"
uv run ruff check .
uv run mypy
uv run python tools/sync_skill_assets.py --check
uv run python tools/check_docs.py
uv run python tools/secret_scan.py
```

Opt-in live read integration tests in `tests/integration/` run only when explicitly requested with `uv run pytest -m integration` and `SMARTUP_LIVE_TESTS=1`. Never run write tests against production.

## Migration Information (`2026-12-19`)

- **Canonical host:** `https://app-api.smartup.online` (`116.202.183.98`, TLSv1.3)
- **Retired hosts:** `api.smartup.online` (`NXDOMAIN` as of `2026-12-14`) and `smartup.online` (scheduled retirement `2026-12-19`, release window `23:00–02:00`).
- **Details & cutover plan:** [docs/en/migration-2026.md](docs/en/migration-2026.md) and [catalog/migration.json](catalog/migration.json).

## Contribution & Roadmap

- Contributions must follow [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md) (no customer data, org IDs, usernames, or credentials).
- Project roadmap (Phases `0.1` through `8`): [ROADMAP.md](ROADMAP.md).
- Canonical documentation language is **English**; planned Russian (`ru`) and Uzbek (`uz`) translations follow [docs/i18n/README.md](docs/i18n/README.md).
