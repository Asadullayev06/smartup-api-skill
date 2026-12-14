# Licensing, Provenance & Vendor Redistribution Boundaries (`F37`)

## 1. Repository License Scope

The [MIT License](../../LICENSE) applies strictly to original artifacts authored by **SmartUp API Skill** contributors:

- Python package source (`src/smartup/`) and verification/reconciliation tools (`tools/`)
- JSON schemas (`schemas/`), skill scripts (`skills/smartup-api/scripts/`), and evaluation cases (`tests/evaluations/`)
- Original user, integration, architecture, migration, and security documentation (`docs/`, `skills/smartup-api/references/`)
- Synthetic fixtures (`examples/synthetic/`, `synthetic_request_example`, `synthetic_response_example`)

It does **not** grant rights to or relicense third-party trademarks, proprietary software, or vendor documentation owned by **Green White Solutions** / **Smartup Holding Limited**. See [NOTICE](../../NOTICE).

## 2. Factual Interoperability Metadata vs. Vendor Content Removal (`F37`)

During Phase 0.3 (`F37`), the canonical catalog and reconciliation pipeline (`tools/reconcile_catalog.py`) were audited for vendor redistribution risks:

- **Verbatim parameter prose removed:** HTML-stripped parameter descriptions from the official portal (`21.09.2026`) are **no longer** copied into `FieldSummary.notes` across `catalog/catalog.json` or packaged `src/smartup/_data/catalog.json`. Instead, `FieldSummary.notes` retains only concise contributor-authored technical notes (documented enum codes, server-ignored request behavior, or uncertainty flags).
- **Proprietary bundles kept out of public repo:** Reacquired raw portal bundles remain local-only under gitignored `raw_captures/` and are excluded from git history and release archives.
- **Synthetic examples only:** Catalog examples use synthetic placeholders (`Example Trading LLC`, `person@example.com`, `001`, synthetic codes/dates) rather than production customer records.

## 3. Source Attribution & Provenance Tracking

Every documented operation records its `official_origin_badge` and `evidence_sources` referencing the publicly accessible official portal (`https://api.greenwhite.uz/`, release `21.09.2026`). At the field level:

- `official_table_and_example` (`source_verified`): Exact dotted path (or unambiguous suffix match) reconciled between parameter table and example.
- `official_table_only` (`source_verified`): Top-level documented parameter absent from the official example.
- `official_example_only` (`example_verified`): Field observed in the official example payload without a parameter-table row (`notes` / `unknown_semantics_notes` record the gap).
- `ambiguous_leaf_match_uncertain` (`uncertain`): Leaf-name collision across `28` parameter tables or mismatched parent paths in `en.json` (`258` nested fields marked `uncertain` instead of guessing wrong parent bindings).

## 4. Open Vendor Clarification Items

Unresolved legal/commercial questions tracked in [vendor-request.md](../../skills/smartup-api/references/vendor-request.md) include written vendor confirmation for:

1. Permitted redistribution scope for machine-readable interoperability catalogs derived from public SmartUp API docs.
2. Official test/sandbox account provisioning and `External API` org-isolation policies (`F21`).
3. Authoritative `project_code` routing headers across hybrid `/b/anor/...` endpoints (`v2_action_export`).
