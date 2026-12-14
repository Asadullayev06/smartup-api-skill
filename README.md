# SmartUp API Skill & Integration Toolkit

[![CI](https://github.com/Asadullayev06/smartup-api-skill/actions/workflows/ci.yml/badge.svg)](https://github.com/Asadullayev06/smartup-api-skill/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB.svg)](pyproject.toml)

Open-source **SmartUp** ecosystem knowledge base, portable [Agent Skills](https://agentskills.io/specification) package, hierarchical API catalog, Python verification toolkit, and architecture blueprints for AI agents and business automation systems.

> [!IMPORTANT]
> **Independence Disclaimer:** This is an independent, community-maintained open-source project. It is **not** officially affiliated with, endorsed by, or maintained by SmartUp, Smartup Holding Limited, or Green White Solutions. The MIT License applies strictly to original code, schemas, synthetic fixtures, and original technical documentation authored in this repository; official SmartUp documentation and trademarks remain the property of their respective owners.

> [!WARNING]
> **Development Status (`v0.3.0-alpha` — Phase 0.3 Knowledge-Only & Offline Verification Alpha):** All `97` official endpoints have source-reconciled hierarchical schemas (`1,366` request fields, `2,381` response fields, `258` explicit uncertain leaf-collision fields across `43` operations) and schema-valid synthetic examples. **Live SmartUp execution and write transport remain disabled by default (`F32`/`F34`/`F36`)** and authenticated probing remains **suspended** under `F21` (`ORG-INC-FD98750B16B3`).

---

## Ecosystem Mission (7 Supported Capabilities)

1. **SmartUp application usage assistance** — modules, O2C/P2P lifecycles, permissions, and troubleshooting ([business-workflows.md](skills/smartup-api/references/business-workflows.md)).
2. **SmartUp business terminology & workflows** — filials, rooms, robots, price types, contracts, and returns usable **without credentials, Python, or MCP** ([quickstart.md](skills/smartup-api/references/quickstart.md)).
3. **Existing application integration** — host migration (`2026-12-19` cutover), error-envelope handling, branch isolation, and `Decimal` + leading-zero parsing.
4. **New application development** — `8` architecture blueprints mapped to documented operation IDs and capability gaps: **PostgreSQL sync**, **price monitoring bots**, **inventory dashboards**, **sales analytics**, **customer debt reporting**, **order management**, **Excel export**, and **multi-branch reporting** ([integration-blueprints.md](skills/smartup-api/references/integration-blueprints.md)).
5. **AI-powered business analysis** — guidance for [Official SmartUp MCP](skills/smartup-api/references/official-mcp.md) (`https://mcp.greenwhite.uz/`) and prompt-injection-safe REST framing.
6. **Authorized operational automation** — read-only defaults, bounded probes, cross-platform SQLite `F21` lock (`F31`), signed `LiveAuthorizationBoundary` (`F32`), full-context `TrustedApprovalBoundary` (`F27`/`F34`), and alpha runtime activation disablement (`F36`).
7. **Troubleshooting & migration assistance** — semantic capture comparison (`compare_captures_semantic` / `compare_shapes.py`) and `API-D01`–`API-D11` quirk diagnostics.

## Implemented Components (`v0.3.0-alpha`)

| Capability | Status | Notes |
| --- | --- | --- |
| Portable Agent Skill (`skills/smartup-api/`) | **Available** | Agent Skills spec compliant (`0.3.0-alpha`), [7-step quickstart](skills/smartup-api/references/quickstart.md), progressive disclosure, stdlib validators |
| Source-reconciled API catalog (`catalog/catalog.json`) | **Available** | `97` official endpoints (`1,366` req / `2,381` resp fields; verbatim vendor prose removed and ambiguous matches marked `uncertain` per `F37`) + `1` unsupported (`staff_export`) |
| Canonical evidence store (`src/smartup/evidence.py`) | **Available** | Preserves `54` Phase 0.2.1 captures as `historical_unbound` (`executed_at="unrecorded_historical"`) + `44` `unavailable`, requires `TrustedEvidenceAuthority` HMAC review (`F33`/`F36`) |
| Packaged wheel resource loader (`src/smartup/resources.py`) | **Available** | `importlib.resources` loader over `src/smartup/_data/`, verified in clean wheel installs |
| Contract & wire validator (`src/smartup/contracts.py`) | **Available** | Validates nested trees, independent presence/nullability/empty strings (`F25`), required `limits`, `Decimal`, & top-level array requests (`F24`/`F29`) |
| Security & approval engine (`src/smartup/security.py`) | **Available (Writes Disabled)** | `prepare_write_approval` -> `TrustedApprovalBoundary` (`F27`), all-controls-required `assert_operation_allowed` (`F34`), runtime activation disabled in alpha (`F36`) |
| Cross-platform verifier & F21 lock (`src/smartup/read_verifier.py`) | **Available (Live Disabled)** | SQLite `BEGIN IMMEDIATE` coordination (`F31`), signed `LiveAuthorizationBoundary` (`F32`), `10` independent verification dimensions (`F22`) |
| Semantic migration comparator (`src/smartup/migration.py`) | **Available** | Business-key alignment, `Decimal` & date equivalence, sanitized field-path diffs (`F10`) |
| Live Python SDK writes & custom MCP server | **Planned (Phases 2–5)** | Writes & activation remain disabled until org-isolation clearance & Phase 4 sandbox write/read-back gates |

## Installation

### Python Development Environment (`uv` + Python 3.12+)

```bash
git clone https://github.com/Asadullayev06/smartup-api-skill.git
cd smartup-api-skill
uv sync --extra dev
uv run pytest
```

### AI Agent Skill Installation & Platform Compatibility

Start with [skills/smartup-api/references/quickstart.md](skills/smartup-api/references/quickstart.md) for the `7` credential-free workflows. Compatibility status is reported conservatively:

| AI Platform / Client | Install Path | Verification Level in This Release |
| --- | --- | --- |
| **Agent Skills Spec (`skills/smartup-api/`)** | Unpack `smartup-api-skill-v0.3.0-alpha.zip` | **Installation, ZIP packaging, frontmatter/disclosure & deterministic EN/RU/UZ rule routing tested** |
| **Google Antigravity** | `<workspace>/.agents/skills/smartup-api/` | **Documented-only in this release** (external `antigravity` CLI runtime unavailable in test VM; no live LLM evals run) |
| **Claude Code** | `~/.claude/skills/smartup-api/` or `<project>/.claude/skills/smartup-api/` | **Documented-only** (no live `claude` CLI runtime in test VM) |
| **OpenAI Codex** | `~/.codex/skills/smartup-api/` | **Documented-only** (no live `codex` CLI runtime in test VM) |
| **Cursor** | `<project>/.cursor/skills/smartup-api/` | **Documented-only** (no live `cursor` runtime in test VM) |
| **Gemini CLI / Hermes Agent** | Point skill discovery to `skills/smartup-api/SKILL.md` | **Documented-only** (no live `gemini`/`hermes` CLI runtime in test VM) |

Optional standalone stdlib checks (zero external dependencies):

```bash
python skills/smartup-api/scripts/validate_catalog.py skills/smartup-api/assets/catalog.json
python skills/smartup-api/scripts/compare_shapes.py examples/synthetic/old_order_export.json examples/synthetic/new_order_export.json --key order
```

## API Coverage, Evidence & Licensing

Reconciled against [api.greenwhite.uz](https://api.greenwhite.uz/) (release `21.09.2026`) and Phase 0.2.1 sanitized captures (see [NOTICE](NOTICE) and [licensing & provenance](docs/en/licensing-and-provenance.md)):

| Metric | Count | Status |
| --- | ---: | --- |
| Officially documented endpoints | **97** | `54` read, `35` write, `8` destructive (all `POST`, **all `enabled: false`**) |
| Source-reconciled schemas & valid fixtures | **97 / 97** | `1,366` req / `2,381` resp fields (`258` ambiguous-leaf fields marked `uncertain` per `F37`) |
| Canonical evidence records (`verification_evidence.json`) | **98** | `54` `historical_unbound` (`executed_at="unrecorded_historical"`), `44` `unavailable`, `0` `runtime_bound` (`F33`) |
| Historical sampled live reads (`passed` Phase 0.2.1) | **8 / 54** | Preserved as historical observations only (`header_only_unverified`; not activation-eligible) |
| Full contract production-ready verified | **0 / 97** | Held at `0` pending F21 org-isolation clearance & `TrustedEvidenceAuthority` review (`F22`/`F36`) |
| Pending / failed / blocked reads with safe test plans | **46 / 54** | `32` empty-window, `8` `probe_blocked`, `3` `401`/`403`, `3` failed (`v2_order_list`, `cashin`, `visit:aggregated_export`) |

See [catalog/read_verification_matrix.json](catalog/read_verification_matrix.json), [catalog/coverage_matrix.json](catalog/coverage_matrix.json), [docs/en/org-isolation-and-suspension.md](docs/en/org-isolation-and-suspension.md), [docs/en/licensing-and-provenance.md](docs/en/licensing-and-provenance.md), and [docs/en/release-v0.3.0-alpha.md](docs/en/release-v0.3.0-alpha.md).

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
