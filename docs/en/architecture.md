# Architecture

## Design Principles
1. **Progressive Disclosure for AI Agents:** `skills/smartup-api/SKILL.md` stays concise and actionable (`<150` lines), pointing agents to modular `references/` files and a compact `assets/catalog.json` index synchronized from `catalog/catalog.json`.
2. **Programmatic Safety:** Access rules, host allowlists, write approvals, secret redaction, and untrusted-data framing live in `src/smartup/`, not only in natural-language prompts.
3. **Version-Neutral Operation Modeling:** Each endpoint record carries `api_version` (`classic`, `v2-list`, `v2-export`, `v3`), pagination mode, envelope keys, and `has_limits_object`, allowing future SmartUp API versions to coexist cleanly.
4. **Phased Delivery Without Placeholders:** Phase 0.1 ships verified schemas, catalog governance, security primitives, migration diagnostics, and offline tests—without stubbed live HTTP clients masquerading as working integrations.

## Component Map
- `catalog/`: Canonical 98-operation catalog (`catalog.json`), migration findings (`migration.json`), official MCP analysis (`mcp_official.json`), and domain coverage matrix (`coverage_matrix.json`).
- `schemas/`: Draft 2020-12 JSON Schemas for canonical and skill catalogs.
- `skills/smartup-api/`: Standalone [Agent Skills](https://agentskills.io/specification)-compliant skill directory with stdlib validation/comparison scripts.
- `src/smartup/`: Typed Pydantic v2 models, catalog lifecycle validator, security policy enforcement, and migration capture comparator.
- `tools/`: Synchronization verifier (`sync_skill_assets.py`), documentation link/frontmatter checker (`check_docs.py`), and secret scanner (`secret_scan.py`).
- `tests/`: Unit, contract, security, opt-in integration, and EN/RU/UZ AI evaluation suites.
