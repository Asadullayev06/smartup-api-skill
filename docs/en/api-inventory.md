# SmartUp API Inventory Summary

Reconciled `2026-12-14` against [api.greenwhite.uz](https://api.greenwhite.uz/) (release `21.09.2026`) and `ASPanferov/smartup-mcp` (`57cc948028f7bac7721fd13abd239db87e197605`).

## Totals
- **Officially documented operations:** `97` (`54` read, `35` write, `8` destructive). All `97` use HTTP `POST`.
- **Confirmed unsupported candidates:** `1` (`/b/anor/mxsx/mr/staff$export` — absent from official docs, reported `404` in third-party integration).
- **Live-verified operations:** `0` (`enabled: false` across all entries).

## Cross-Cutting Findings
1. **Three API Generations:**
   - **Classic** (`/b/trade/txs/...`, `/b/anor/mxsx/...`): Body filters, returns `{<entity>[], limits}` on exports and `{successes[], errors[], limits}` on imports.
   - **API v2 List** (`/b/anor/api/v2/...$list`): Header-based `cursor`/`limit` (max `1000`) incremental change feed ordered by `modified_id`, ending at `meta.next_cursor == "-1"`. No `limits` object.
   - **API v2 Exports & v3** (`:export`, `price_type$export`, `product_price$export`, `v3/tdeal/order$export`): Mixed shapes (`price_type$export` returns `{count, data}`, whereas `product_price$export` returns `{inventory}`; `v3/tdeal/order$export` pages with `page_number` at `100` rows/page).
2. **`project_code` Header Discrepancy:** Official guide rules state `project_code` must match the segment after `/b/` (`trade`, `anor`, `clinic`, `telecom`), yet `73` endpoint documentation pages show `project_code=trade` in header examples for `/b/anor/...` routes. Phase 0.2 live testing must confirm server routing behavior.
3. **Documented Capability Gaps:** No public REST endpoints exist for Units of Measurement CRUD, Staff directory (`staff$export` is unsupported), Tasks module, generic file attachments, Easy Reports execution, user/role permissions CRUD, or quota administration.

See [../../catalog/coverage_matrix.json](../../catalog/coverage_matrix.json) and [../../catalog/catalog.json](../../catalog/catalog.json) for full structured metadata.
