# API Coverage & Known Gaps

Checked: `2026-12-14` against [api.greenwhite.uz](https://api.greenwhite.uz/) (`21.09.2026`) and `ASPanferov/smartup-mcp`.

- **Documented official endpoints:** `97` (`54` read, `35` write, `8` destructive).
- **Confirmed unsupported candidate:** `1` (`/b/anor/mxsx/mr/staff$export` — confirmed absent in official docs and reported `404` in third-party code).
- **Live-verified operations:** `0` (`inventory_complete: false`).

## Documented capability gaps
- **Units of measurement:** Embedded in item/order fields (`measure_id`, `measure_name`, `unit_of_measure_name`); no standalone UOM endpoint.
- **Staff / HR directory:** No `staff$export`; agent/van assignments live on `robot$export` and historical orders.
- **Tasks module, file attachments, Easy Reports, permissions CRUD, and API quota admin:** No public REST endpoints documented.
- **Discounts:** Active promos are readable via `action:export`, but standalone discount-rule management is not documented.

See `catalog/coverage_matrix.json` for the complete domain-by-domain mapping.
