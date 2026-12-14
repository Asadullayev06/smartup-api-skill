# SmartUp API Module Reference: `warehouse`

Generated from `catalog/catalog.json` (`20` operations, all HTTP `POST`, `enabled: false`).
Use `scripts/search_api.py --show <operation_id>` for full field schemas.

| Operation ID | Risk | Gen | Path | Pagination | Status | Key Params |
| --- | --- | --- | --- | --- | --- | --- |
| `cross_organizational_movement_export` | `read` | `classic` | `/b/anor/mxsx/mfm/movement$export` | `none` | `officially_documented` | `filial_codes`, `filial_code`, `external_id`, `movement_id` |
| `extra_cost_export` | `read` | `classic` | `/b/anor/mxsx/mkw/extra_cost$export` | `default-30-day-window` | `officially_documented` | `filial_code` |
| `internal_movement_export` | `read` | `classic` | `/b/anor/mxsx/mkw/movement$export` | `none` | `officially_documented` | `filial_codes`, `filial_code`, `external_id`, `movement_id` |
| `purchase_export` | `read` | `classic` | `/b/anor/mxsx/mkw/purchase$export` | `default-30-day-window` | `officially_documented` | `filial_codes`, `filial_code`, `external_id`, `purchase_id` |
| `receipts_to_warehouse_export` | `read` | `classic` | `/b/anor/mxsx/mkw/input$export` | `none` | `officially_documented` | `filial_codes`, `filial_code`, `external_id`, `input_id` |
| `return_to_suppliers_export` | `read` | `classic` | `/b/anor/mxsx/mkw/return$export` | `none` | `officially_documented` | `filial_codes`, `filial_code`, `external_id`, `return_id` |
| `stocktaking_export` | `read` | `classic` | `/b/anor/mxsx/mkw/stocktaking$export` | `none` | `officially_documented` | `filial_codes`, `filial_code`, `external_id`, `stocktaking_id` |
| `warehouse_export` | `read` | `classic` | `/b/anor/mxsx/mkw/warehouse$export` | `none` | `officially_documented` | `warehouse_id`, `code`, `begin_created_on`, `end_created_on` |
| `write_off_export` | `read` | `classic` | `/b/anor/mxsx/mkw/writeoff$export` | `none` | `officially_documented` | `filial_codes`, `filial_code`, `external_id`, `writeoff_id` |
| `cross_organizational_movement_import` | `write` | `classic` | `/b/anor/mxsx/mfm/movement$import` | `none` | `officially_documented` | `movement` |
| `cross_organizational_movement_status_change` | `destructive` | `classic` | `/b/anor/mxsx/mfm/movement$change_status` | `none` | `officially_documented` | `movement` |
| `extra_cost_import` | `write` | `classic` | `/b/anor/mxsx/mkw/extra_cost$import` | `none` | `officially_documented` | `extra_cost` |
| `internal_movement_import` | `write` | `classic` | `/b/anor/mxsx/mkw/movement$import` | `none` | `officially_documented` | `movement` |
| `marking_disaggregation` | `destructive` | `classic` | `/b/anor/mxsx/mkw/marking_disaggregation$disaggregate` | `none` | `officially_documented` | `disaggregation` |
| `purchase_import` | `write` | `classic` | `/b/anor/mxsx/mkw/purchase$import` | `none` | `officially_documented` | `purchase` |
| `receipts_to_warehouse_import` | `write` | `classic` | `/b/anor/mxsx/mkw/input$import` | `none` | `officially_documented` | `input` |
| `return_to_suppliers_import` | `write` | `classic` | `/b/anor/mxsx/mkw/return$import` | `none` | `officially_documented` | `return` |
| `stocktaking_import` | `write` | `classic` | `/b/anor/mxsx/mkw/stocktaking$import` | `none` | `officially_documented` | `stocktaking` |
| `warehouse_import` | `write` | `classic` | `/b/anor/mxsx/mkw/warehouse$import` | `none` | `officially_documented` | `warehouse` |
| `write_off_import` | `destructive` | `classic` | `/b/anor/mxsx/mkw/writeoff$import` | `none` | `officially_documented` | `writeoff` |
