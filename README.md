# SmartUp API Skill & Integration Toolkit

[![CI](https://github.com/Asadullayev06/smartup-api-skill/actions/workflows/ci.yml/badge.svg)](https://github.com/Asadullayev06/smartup-api-skill/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB.svg)](pyproject.toml)

Open-source **SmartUp** ecosystem knowledge base, portable [Agent Skills](https://agentskills.io/specification) package, hierarchical API catalog, Python verification toolkit, and architecture blueprints for AI agents and business automation systems.

> [!IMPORTANT]
> **Independence Disclaimer:** This is an independent, community-maintained open-source project. It is **not** officially affiliated with, endorsed by, or maintained by SmartUp, Smartup Holding Limited, or Green White Solutions. The MIT License applies strictly to original code, schemas, synthetic fixtures, and original technical documentation authored in this repository; official SmartUp documentation and trademarks remain the property of their respective owners.

> [!WARNING]
> **Development Status (`v0.4.0-alpha` — Phase 1 Knowledge Intelligence & Developer Experience):** All `97` official endpoints have source-reconciled hierarchical schemas (`1,224` request fields, `2,381` response fields, `2,136` explicit `unknown` response-presence fields preserved, and nested field ambiguities reduced from `258` -> `149` across prioritized master-data & order schemas) plus valid synthetic fixtures. **Live SmartUp execution and write transport remain disabled by default (`F32`/`F34`/`F36`)** and authenticated probing remains **suspended** under `F21` (`ORG-INC-FD98750B16B3`).

---

## Ecosystem Mission (7 Supported Capabilities)

1. **SmartUp application usage assistance** — full product suite (`SFA`, `DMS`, `FIN`, `B2B Marketplace`, `POS`), O2C/P2P lifecycles, mobile offline queue (`REJECT -> OWNER -> FIX -> REPLAY`), and troubleshooting ([Application Knowledge Base](docs/en/user-guide/README.md) & [business-workflows.md](skills/smartup-api/references/business-workflows.md)).
2. **SmartUp business terminology & workflows** — EN/RU/UZ offline glossary, filials, rooms, robots, price types, contracts, and returns usable **without credentials, Python, or MCP** ([quickstart.md](skills/smartup-api/references/quickstart.md)).
3. **Existing application integration** — offline multilingual API search (`search_api.py`), safe code generation (`Python`, `JavaScript`, `TypeScript`, `cURL`), `14` [Integration Recipes](docs/en/recipes/README.md), and host migration (`2026-12-19` cutover).
4. **New application development** — `3` mock-backed tested reference applications (**SmartUp API Explorer**, **Product & Price Monitor**, **PostgreSQL Sync Simulator**) paired with `14` recipes mapped to canonical catalog IDs ([integration-blueprints.md](skills/smartup-api/references/integration-blueprints.md)).
5. **AI-powered business analysis** — guidance for [Official SmartUp MCP](skills/smartup-api/references/official-mcp.md) (`https://mcp.greenwhite.uz/`) and prompt-injection-safe REST framing.
6. **Authorized operational automation** — read-only defaults, bounded probes, cross-platform SQLite `F21` lock (`F31`), signed `LiveAuthorizationBoundary` (`F32`), full-context `TrustedApprovalBoundary` (`F27`/`F34`), and alpha runtime activation disablement (`F36`).
7. **Troubleshooting & migration assistance** — semantic capture comparison (`compare_captures_semantic` / `compare_shapes.py`) and `API-D01`–`API-D11` quirk diagnostics.

## Capability Matrix (`v0.4.0-alpha`)

| Capability | Status | Details & Entry Point |
| --- | --- | --- |
| SmartUp Application Knowledge Base | **Available** | `17` modules across `SFA`/`DMS`/`FIN`/`Marketplace`/`POS` ([docs/en/user-guide/](docs/en/user-guide/README.md)) |
| Offline Multilingual API Discovery | **Available** | EN/RU/UZ search, filtering, related ops & contracts via `src/smartup/discovery.py` + standalone [search_api.py](skills/smartup-api/scripts/search_api.py) + [API Index](docs/en/api-index.md) |
| Offline Code Generation Toolkit | **Available (Writes Disabled)** | `Python`, `JavaScript`, `TypeScript`, `cURL` via `src/smartup/codegen.py` & [generate_snippet.py](tools/generate_snippet.py) |
| Integration Recipes (`14`) | **Available (Documented Design)** | Sync, prices, stock, sales, CRM/ERP, Postgres, Excel, multi-branch, migration & recovery ([docs/en/recipes/](docs/en/recipes/README.md)) |
| Reference Applications (`3`, Mock-Backed) | **Available & Tested** | `ApiExplorerApp`, `PriceMonitorApp`, `PostgresSyncSimulator` under `src/smartup/apps/` |
| Portable Agent Skill (`skills/smartup-api/`) | **Available** | Progressive disclosure (`SKILL.md`), module indexes ([modules/](skills/smartup-api/references/modules/README.md)), `operation_index.json` |
| Evaluation Benchmark (`192` Cases) | **Available (Offline Deterministic)** | `168` EN/RU/UZ + `24` held-out; `56.7%` Top-1 / `84.2%` Top-5 / `0.672` MRR ([evaluation-benchmark.md](docs/en/evaluation-benchmark.md); LLM evals `not_evaluated`) |
| Contract & Wire Governance (`src/smartup/`) | **Available** | `97` official contracts (`149` remaining uncertain shared-table sub-fields), `2,136` unknown response flags, `Decimal`, `F01`–`F37` safety controls |
| Live API Verification & Write Execution | **Suspended / Disabled** | `ORG-INC-FD98750B16B3` active lock ([live-verification-architecture.md](docs/en/live-verification-architecture.md)); writes & runtime activation disabled |

## Installation & Quick-Start

Start with [docs/en/developer-quickstart.md](docs/en/developer-quickstart.md) (`5` persona workflows) or [skills/smartup-api/references/quickstart.md](skills/smartup-api/references/quickstart.md).

### Python Environment (`uv` + Python 3.12+)

```bash
git clone https://github.com/Asadullayev06/smartup-api-skill.git
cd smartup-api-skill
uv sync --extra dev
uv run pytest
```

### Offline Discovery & Codegen Examples

```bash
# Multilingual standalone search (stdlib only)
python skills/smartup-api/scripts/search_api.py --query "заказ" --risk read
python skills/smartup-api/scripts/search_api.py --query "qoldiq ombor" --json
python skills/smartup-api/scripts/search_api.py --show v2_inventory_list

# Safe offline client code generation (writes remain dry-run only)
uv run python tools/generate_snippet.py v2_inventory_list --lang python
uv run python tools/generate_snippet.py price_type --lang typescript

# Reference App A (SmartUp API Explorer)
uv run python -m smartup.apps.api_explorer --query "narx"
```

### AI Agent Environments (`v0.4.0-alpha`)

See [docs/en/platforms.md](docs/en/platforms.md) for verified install paths across **Google Antigravity** (`.agents/skills/`), **OpenAI Codex** (`.agents/skills/`), **Claude Code** (`.claude/skills/`), **Cursor** (`.cursor/skills/`), **Gemini CLI** (`.gemini/skills/`), and **Hermes Agent** (`~/.hermes/skills/`). Note: external AI CLI runtimes were unavailable in this CI VM, so live LLM evaluations remain unexecuted (`live_model_evals_executed: false`).

## API Coverage, Verification & Known Limitations

Reconciled against [api.greenwhite.uz](https://api.greenwhite.uz/) (release `21.09.2026`); see [NOTICE](NOTICE) and [licensing & provenance](docs/en/licensing-and-provenance.md):

| Metric | Count | Status |
| --- | ---: | --- |
| Officially documented endpoints | **97** | `54` read, `35` write, `8` destructive (all `POST`, **all `enabled: false`**) + `1` unsupported (`staff_export`) |
| Source-reconciled schemas & valid fixtures | **97 / 97** | `1,224` req / `2,381` resp fields (`2,136` explicit `unknown` presence fields; `149` uncertain shared-table fields) |
| Canonical evidence records (`verification_evidence.json`) | **98** | `54` `historical_unbound`, `44` `unavailable`, `0` `runtime_bound` (`F33`) |
| Historical sampled live reads | **8 / 54** | Historical observations only (`header_only_unverified`; not activation-eligible) |
| Full contract production-ready verified | **0 / 97** | Held at `0` pending `ORG-INC-FD98750B16B3` org-isolation clearance & `TrustedEvidenceAuthority` review |

## Quality Gates & Testing

```bash
uv run pytest -m "not integration" -v
uv run ruff check .
uv run mypy
uv run python tools/sync_skill_assets.py --check
uv run python tools/check_docs.py
uv run python tools/secret_scan.py
uv run python tools/run_eval_benchmark.py
```

## Migration (`2026-12-19`), Contribution & Multilingual Website Structure

- **Canonical host:** `https://app-api.smartup.online` (`api.smartup.online` `NXDOMAIN`; `smartup.online` cutoff **`2026-12-19`**; see [docs/en/migration-2026.md](docs/en/migration-2026.md)).
- **Multilingual website structure:** Static-site ready ([mkdocs.yml](mkdocs.yml)) with English canonical docs ([docs/en/user-guide/](docs/en/user-guide/README.md)), Russian hub ([docs/ru/README.md](docs/ru/README.md)), Uzbek hub ([docs/uz/README.md](docs/uz/README.md)), and [docs/i18n/README.md](docs/i18n/README.md).
- Contributions must follow [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md). Project roadmap: [ROADMAP.md](ROADMAP.md).

