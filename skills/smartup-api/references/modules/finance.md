# SmartUp API Module Reference: `finance`

Generated from `catalog/catalog.json` (`7` operations, all HTTP `POST`, `enabled: false`).
Use `scripts/search_api.py --show <operation_id>` for full field schemas.

| Operation ID | Risk | Gen | Path | Pagination | Status | Key Params |
| --- | --- | --- | --- | --- | --- | --- |
| `bank_statements_export` | `read` | `classic` | `/b/anor/mxsx/mkcs/bank_operation$export` | `none` | `officially_documented` | `filial_codes`, `filial_code`, `external_id`, `operation_id` |
| `cash_operations_export` | `read` | `classic` | `/b/anor/mxsx/mkcs/cash_operation$export` | `none` | `officially_documented` | `filial_codes`, `filial_code`, `external_id`, `operation_id` |
| `cashin` | `read` | `classic` | `/b/trade/txs/tcs/cashin$export` | `none` | `officially_documented` | `filial_codes`, `filial_code`, `external_id`, `cashin_id` |
| `bank_statements_import` | `write` | `classic` | `/b/anor/mxsx/mkcs/bank_operation$import` | `none` | `officially_documented` | `bank_operation` |
| `cash_operations_import` | `write` | `classic` | `/b/anor/mxsx/mkcs/cash_operation$import` | `none` | `officially_documented` | `cash_operation` |
| `payments_from_clients_import` | `write` | `classic` | `/b/trade/txs/tcs/cashin$import` | `none` | `officially_documented` | `cashin` |
| `payments_from_clients_offsetting_cancel` | `destructive` | `classic` | `/b/trade/txs/tcs/cashin$offsetting_cancel` | `none` | `officially_documented` | `offsetting_cancel` |
