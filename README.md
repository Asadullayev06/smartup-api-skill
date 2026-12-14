# SmartUp API Skill & Integration Toolkit

[![CI](https://github.com/Asadullayev06/smartup-api-skill/actions/workflows/ci.yml/badge.svg)](https://github.com/Asadullayev06/smartup-api-skill/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB.svg)](pyproject.toml)

Open-source **SmartUp** ecosystem knowledge base, portable [Agent Skills](https://agentskills.io/specification) package, hierarchical API catalog, Python verification toolkit, and architecture blueprints for AI agents and business automation systems.

> [!IMPORTANT]
> **Independence Disclaimer:** This is an independent, community-maintained open-source project. It is **not** officially affiliated with, endorsed by, or maintained by SmartUp, Smartup Holding Limited, or Green White Solutions. The MIT License applies strictly to original code, schemas, synthetic fixtures, and original technical documentation authored in this repository; official SmartUp documentation and trademarks remain the property of their respective owners.

> [!WARNING]
> **Development Status (`v0.3.0-alpha` — Phase 0.2.2 Organization Isolation, Contract Accuracy & Hardening):** All `97` official endpoints have source-verified hierarchical schemas (`1,413` request fields, `2,381` response fields) and schema-valid examples (including `product_photo_import` top-level arrays). **Authenticated live SmartUp testing is currently SUSPENDED** under the fail-closed `F21` organization-scope incident lock triggered by `v2_order_list` (`org_mismatch`) pending administrator isolation confirmation. All catalog operations remain `enabled: false` and writes remain disabled.

---

## Ecosystem Mission (7 Supported Capabilities)

1. **SmartUp application usage assistance** — modules, O2C/P2P lifecycles, permissions, and troubleshooting ([business-workflows.md](skills/smartup-api/references/business-workflows.md)).
2. **SmartUp business terminology & workflows** — filials, rooms, robots, price types, contracts, and returns usable **without credentials, Python, or MCP**.
3. **Existing application integration** — host migration (`2026-12-19` cutover), error-envelope handling, branch isolation, and `Decimal` + leading-zero parsing.
4. **New application development** — `8` architecture blueprints mapped to documented operation IDs and capability gaps: **PostgreSQL sync**, **price monitoring bots**, **inventory dashboards**, **sales analytics**, **customer debt reporting**, **order management**, **Excel export**, and **multi-branch reporting** ([integration-blueprints.md](skills/smartup-api/references/integration-blueprints.md)).
5. **AI-powered business analysis** — guidance for [Official SmartUp MCP](skills/smartup-api/references/official-mcp.md) (`https://mcp.greenwhite.uz/`) and prompt-injection-safe REST framing.
6. **Authorized operational automation** — read-only defaults, bounded probes, fail-closed `F21` suspension lock, full-context `TrustedApprovalBoundary`, and runtime evidence enforcement (`F28`).
7. **Troubleshooting & migration assistance** — semantic capture comparison (`compare_captures_semantic` / `compare_shapes.py`) and `API-D01`–`API-D11` quirk diagnostics.

## Implemented Components (`v0.3.0-alpha`)

| Capability | Status | Notes |
| --- | --- | --- |
| Portable Agent Skill (`skills/smartup-api/`) | **Available** | Agent Skills spec compliant (`0.3.0-alpha`), progressive disclosure, offline knowledge & stdlib tools |
| Source-reconciled API catalog (`catalog/catalog.json`) | **Available** | `97` official endpoints (`1,413` req / `2,381` resp fields with provenance, `WireTypeSpec`, & explicit `unknown`s) + `1` unsupported (`staff_export`) |
| Canonical evidence store (`src/smartup/evidence.py`) | **Available** | Reconciles `54` sanitized captures + `44` unavailable entries into `catalog/verification_evidence.json`; separates integrity from authenticity (`F26`) |
| Packaged wheel resource loader (`src/smartup/resources.py`) | **Available** | `importlib.resources` loader over `src/smartup/_data/`, verified in clean wheel installs |
| Contract & wire validator (`src/smartup/contracts.py`) | **Available** | Validates nested trees, independent presence/nullability/empty strings (`F25`), endpoint wire variants, `Decimal`, & top-level array requests (`F24`/`F29`) |
| Security & approval engine (`src/smartup/security.py`) | **Available** | `prepare_write_approval` -> `TrustedApprovalBoundary` (`F27`), SQLite replay/revocation, & `validate_operation_activation` runtime enforcement (`F28`) |
| Bounded read verifier & F21 lock (`src/smartup/read_verifier.py`) | **Available (Live Suspended)** | Persistent file-locked org-mismatch suspension (`F21`), `10` independent verification dimensions (`F22`), global vs org-scoped taxonomy |
| Semantic migration comparator (`src/smartup/migration.py`) | **Available** | Business-key alignment, `Decimal` & date equivalence, sanitized field-path diffs (`F10`) |
| Live Python SDK writes & MCP server | **Planned (Phases 2–5)** | Writes remain disabled until org-isolation clearance & Phase 4 sandbox write/read-back gates |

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

Reconciled against [api.greenwhite.uz](https://api.greenwhite.uz/) (release `21.09.2026`), `ASPanferov/smartup-mcp`, and Phase 0.2.1 sanitized captures (live testing currently **suspended** per [org isolation policy](docs/en/org-isolation-and-suspension.md)):

| Metric | Count | Status |
| --- | ---: | --- |
| Officially documented endpoints | **97** | `54` read, `35` write, `8` destructive (all `POST`, all `enabled: false`) |
| Source-reconciled schemas & valid fixtures | **97 / 97** | Including `product_photo_import` top-level array & `2,136` explicit `unknown` response fields |
| Canonical evidence records (`verification_evidence.json`) | **98** | `54` local captures ingested (`pending_operator_review` / `rejected_org_mismatch`), `44` `unavailable` |
| Sampled live reads (`passed` Phase 0.2.1) | **8 / 54** | `price_type$export` + `7` `v2-$list` company-global reference feeds (`header_only_unverified`) |
| Full contract production-ready verified | **0 / 97** | Held at `0` pending F21 org-isolation confirmation & operator review (`F22`/`F26`) |
| Pending / failed / blocked reads with safe test plans | **46 / 54** | `32` empty-window, `8` `probe_blocked`, `3` `401`/`403`, `3` failed (`v2_order_list`, `cashin`, `visit:aggregated_export`) |

See [catalog/read_verification_matrix.json](catalog/read_verification_matrix.json), [catalog/coverage_matrix.json](catalog/coverage_matrix.json), [docs/en/org-isolation-and-suspension.md](docs/en/org-isolation-and-suspension.md), and [docs/en/release-v0.3.0-alpha.md](docs/en/release-v0.3.0-alpha.md).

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
