# Role-Based Quick-Start Examples (`5` Personas)

All examples below work **completely offline without SmartUp credentials**. Live API requests remain suspended (`ORG-INC-FD98750B16B3`) and write execution remains disabled.

## 1. SmartUp Business User (No Python or Credentials)

Read [SmartUp Application Knowledge Base](user-guide/README.md) or ask your AI assistant using the installed skill:
- *"How do SmartUp SFA visits track MML, OSA, and OOS, and how do orders move from Draft to delivery?"*
- *"Why does available inventory differ from total warehouse stock balance during open orders?"*
- *"What should operators do when a mobile sync batch rejects a document (`REJECT -> OWNER -> FIX -> REPLAY`)?"*

## 2. Python Developer

Install the package in a clean virtual environment:

```bash
uv sync --extra dev
```

Discover endpoints, generate safe bounded client code, or inspect a mock-backed reference app:

```python
from smartup.catalog import load_catalog
from smartup.discovery import search_operations
from smartup.codegen import generate_code

catalog = load_catalog()
hits = search_operations(catalog, query="qoldiq ombor", risk="read", limit=5)
snippet = generate_code(catalog, "v2_inventory_list", "python")
print(snippet.code)
```

Or run Reference App A (`SmartUp API Explorer`):

```bash
uv run python -m smartup.apps.api_explorer --query "narx"
uv run python -m smartup.apps.api_explorer --inspect price_type
```

## 3. JavaScript / TypeScript Developer

Generate browser/Node-safe integration snippets with explicit HTTPS, timeout, redirect-error, HTTP `200` error-body checks, and numeric-string preservation:

```bash
uv run python tools/generate_snippet.py v2_inventory_list --lang typescript
uv run python tools/generate_snippet.py price_type --lang javascript
```

For writes (validation/preparation only — network writes disabled):

```bash
uv run python tools/generate_snippet.py order_import --lang javascript
```

## 4. AI Coding Agent

Install `skills/smartup-api/` per [platforms.md](platforms.md). The agent loads `< 150`-line [SKILL.md](../../skills/smartup-api/SKILL.md) first, routes to modular `references/*.md` files only when needed, and uses standalone zero-dependency discovery scripts:

```bash
python skills/smartup-api/scripts/search_api.py --query "остаток" --risk read --json
python skills/smartup-api/scripts/search_api.py --show v2_reconciliation_act_export
```

## 5. Integration Engineer

Review the `14` [Integration Recipes](recipes/README.md), database DDL/sync simulator (`src/smartup/apps/postgres_sync.py`), and [Live Verification Architecture](live-verification-architecture.md):
- Partition PostgreSQL tables by `(filial_id, entity_id)` using `TEXT` for codes/IDs and `NUMERIC(18,4)` for currency/quantities.
- Never assume `api.smartup.online` or `smartup.online`; target `https://app-api.smartup.online` before the `2026-12-19` cutoff (`migration-2026.md`).
- Generate cURL verification templates cleanly:

```bash
uv run python tools/generate_snippet.py order_export --lang curl
```
