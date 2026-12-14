# Architecture

## Design Principles
1. **Progressive Disclosure & Offline Utility:** `skills/smartup-api/SKILL.md` stays concise (`<150` lines) with intent routing to modular `references/` covering SmartUp usage, business workflows, integration blueprints, host migration, official MCP guidance, and security policy—remaining useful without credentials, Python, or MCP access.
2. **Programmatic Safety (`src/smartup/`):** Access rules, host allowlists, library-level live opt-in guards (`F16`), separate legacy-host diagnostic policy (`F02`), actor-bound HMAC write approvals (`F03`/`F04`), secret redaction, sanitized reporting (`F17`), and untrusted-data framing live in Python code rather than prompt text alone.
3. **Hierarchical & Version-Neutral Contracts (`F07`, `F08`):** `models.py` and `contracts.py` model nested objects, array item schemas, enums, date formats, `Decimal` precision, and live numeric-string quirks (`API-D11`) across `classic`, `v2-list`, `v2-export`, and `v3` endpoints.
4. **Evidence-Bound Governance (`F05`, `F06`):** `catalog.py` separates `verification_status` from cryptographically contract-bound `verification_evidence[]` (`contract_hash`, `evidence_hash`, `fixture_hash`), and `resources.py` loads packaged `_data/` resources cleanly from installed wheels.

## Component Map
- `catalog/`: Canonical 98-operation hierarchical catalog (`catalog.json`), `F01`–`F20` + `API-D01`–`API-D11` findings (`findings.json`), 54-read verification matrix (`read_verification_matrix.json`), migration telemetry (`migration.json`), official MCP analysis (`mcp_official.json`), and domain coverage matrix (`coverage_matrix.json`).
- `schemas/`: Draft 2020-12 JSON Schemas for canonical hierarchical catalogs and compact skill catalogs.
- `skills/smartup-api/`: Standalone [Agent Skills](https://agentskills.io/specification)-compliant skill directory with business/blueprint references, compact `assets/catalog.json`, and stdlib validation/semantic comparison scripts.
- `src/smartup/`: Typed Pydantic v2 models (`models.py`), packaged data (`_data/` + `resources.py`), hierarchical contract validator (`contracts.py`), catalog governance (`catalog.py`), auth & proxy Basic Auth (`auth.py`), security & approval engine (`security.py`), bounded read verifier (`read_verifier.py`), and semantic migration comparator (`migration.py`).
- `tools/`: Read verification CLI (`verify_reads.py`), asset & package-data sync verifier (`sync_skill_assets.py`), doc link/frontmatter checker (`check_docs.py`), and secret scanner (`secret_scan.py`).
- `tests/`: Unit, contract, security, opt-in live integration (`-m integration`), wheel/portability, and EN/RU/UZ AI evaluation suites.
