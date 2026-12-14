# SmartUp API Module Reference: `sales`

Generated from `catalog/catalog.json` (`10` operations, all HTTP `POST`, `enabled: false`).
Use `scripts/search_api.py --show <operation_id>` for full field schemas.

| Operation ID | Risk | Gen | Path | Pagination | Status | Key Params |
| --- | --- | --- | --- | --- | --- | --- |
| `marking_code_export` | `read` | `classic` | `/b/anor/mxsx/mdeal/marking_code$export` | `offset-limit` | `officially_documented` | `deal_id` |
| `order_export` | `read` | `classic` | `/b/trade/txs/tdeal/order$export` | `default-30-day-window` | `officially_documented` | `filial_codes`, `filial_code`, `subfilial_codes`, `client_codes` |
| `return_export` | `read` | `classic` | `/b/anor/mxsx/mdeal/return$export` | `none` | `officially_documented` | `filial_codes`, `filial_code`, `external_id`, `deal_id` |
| `visit_aggregated_export` | `read` | `classic` | `/b/trade/txs/tvt/visit:aggregated_export` | `none` | `officially_documented` | `to`, `filial_id` |
| `visit_export` | `read` | `classic` | `/b/trade/txs/tvt/visit$export` | `none` | `officially_documented` | `filial_codes`, `filial_code`, `visit_id`, `external_id` |
| `order_attach_data` | `write` | `classic` | `/b/trade/txs/tdeal/order$attach_data` | `none` | `officially_documented` | `order` |
| `order_attach_marking_codes` | `write` | `classic` | `/b/anor/mxsx/mdeal/order$import_order_marking_codes` | `none` | `officially_documented` | `deal_id`, `products` |
| `order_change_status` | `destructive` | `classic` | `/b/trade/txs/tdeal/order$change_status` | `none` | `officially_documented` | `order` |
| `order_import` | `write` | `classic` | `/b/trade/txs/tdeal/order$import` | `none` | `officially_documented` | `order` |
| `return_import` | `write` | `classic` | `/b/anor/mxsx/mdeal/return$import` | `none` | `officially_documented` | `return` |
