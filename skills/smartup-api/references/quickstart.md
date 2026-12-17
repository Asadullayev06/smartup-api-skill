# Quick-Start Guide (`v0.5.0-alpha` Knowledge, SDK & Offline DevEx)

> [!NOTE]
> `v0.5.0-alpha` (`0.5.0a1`) provides the **reusable SmartUp Python SDK (`SmartUpClient`, `AsyncSmartUpClient`, `SynchronizationEngine`), offline knowledge, API discovery, safe codegen, reference apps, and verification toolkit**. Every catalog operation remains `enabled: false`, live probing is suspended (`F21`/`F32`), and write execution is disabled (`F34`/`F36`). All workflows below work **without API credentials or MCP access** (Python 3.12+ stdlib powers standalone discovery/validation scripts).

## 1. Install the Standalone Skill

Copy `skills/smartup-api/` (or unpack `smartup-api-skill-v0.5.0-alpha.zip`) into your AI agent's skill directory:

- **Google Antigravity:** `<workspace>/.agents/skills/smartup-api/`
- **OpenAI Codex:** `<repo>/.agents/skills/smartup-api/` or `$HOME/.agents/skills/smartup-api/`
- **Claude Code:** `~/.claude/skills/smartup-api/` or `<project>/.claude/skills/smartup-api/`
- **Cursor:** `<project>/.cursor/skills/smartup-api/` or `.agents/skills/smartup-api/`
- **Gemini CLI / Hermes Agent / Agent Skills-compatible tools:** Discover `skills/smartup-api/SKILL.md` (`~/.hermes/skills/smartup-api/`, `<project>/.gemini/skills/smartup-api/`).

Optional stdlib checks (zero third-party Python dependencies):

```bash
python skills/smartup-api/scripts/validate_catalog.py skills/smartup-api/assets/catalog.json
python skills/smartup-api/scripts/search_api.py --query "заказ" --risk read
```

## 2. Ask SmartUp Application Questions (No Credentials Needed)

Prompt your assistant with module or business questions; it routes via `SKILL.md` to [business-workflows.md](business-workflows.md):

> *"How does SmartUp distinguish `filial`, `subfilial`, `room`, and `robot` during Order-to-Cash?"*  
> *"Why can stock `balance` differ from available inventory on a new deal?"*

## 3. Find Documented API Operations (EN / RU / UZ)

Search offline with `scripts/search_api.py --query <text>` or inspect [modules/README.md](modules/README.md), [modules-overview.md](modules-overview.md), [assets/catalog.json](../assets/catalog.json), and [coverage.md](coverage.md):

> *"Which documented read operations export customer balances and debts, and what headers/dates do they require?"*

## 4. Generate Integration Code

Request bounded REST client code honoring SmartUp quirks (`POST` for reads, `project_code` routing, `Decimal` numeric-string parsing, leading-zero string IDs, cursor `next_cursor != "-1"`, and `limits.left_limit_quant`), or run `tools/generate_snippet.py <op_id> --lang python|javascript|typescript|curl`:

> *"Write a Python incremental sync worker for `v2_inventory_list` using cursor pagination and `Decimal` quantities."*

## 5. Design a SmartUp-Powered Application

Use the `8` architecture blueprints in [integration-blueprints.md](integration-blueprints.md) (PostgreSQL warehouse sync, price Telegram bot, inventory dashboard, sales analytics, customer debt tracker, order management, Excel export, multi-branch BI):

> *"Design a PostgreSQL sync schema and daily reconciliation job for orders, returns, and cashins."*

## 6. Diagnose Integration Errors

Troubleshoot HTTP `401`/`403`, HTTP `200` JSON `error_code` envelopes, silent 30-day date windows, quota exhaustion (`limits.has_limit`), `Skip`-mode import drops, or multi-filial stream behavior:

> *"Why did `POST /b/anor/api/v2/mcg/action:export` return `401` when `project_code` was `anor`?"*

## 7. Understand Host Migration (`2026-12-19`)

Inspect host cutover targets (`api.smartup.online` retired -> `smartup.online` cutover `2026-12-19` -> canonical `https://app-api.smartup.online`) via [migration.md](migration.md) or run the offline schema/shape diff script:

```bash
python skills/smartup-api/scripts/compare_shapes.py old_capture.json new_capture.json --key order
```
