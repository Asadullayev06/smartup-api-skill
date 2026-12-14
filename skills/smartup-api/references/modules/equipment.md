# SmartUp API Module Reference: `equipment`

Generated from `catalog/catalog.json` (`7` operations, all HTTP `POST`, `enabled: false`).
Use `scripts/search_api.py --show <operation_id>` for full field schemas.

| Operation ID | Risk | Gen | Path | Pagination | Status | Key Params |
| --- | --- | --- | --- | --- | --- | --- |
| `equipment_balance_export` | `read` | `classic` | `/b/trade/txs/tvt/equipment_balance$export_data` | `offset-limit` | `officially_documented` | `offset`, `limit`, `filial_code`, `room_codes` |
| `equipment_movement_export` | `read` | `classic` | `/b/anor/mxsx/mqpf/equipment_movement$export` | `default-30-day-window` | `officially_documented` | `filial_codes`, `filial_code`, `external_id`, `movement_id` |
| `equipment_request_export` | `read` | `classic` | `/b/anor/mxsx/mqpf/equipment_request$export` | `default-30-day-window` | `officially_documented` | `filial_codes`, `filial_code`, `external_id`, `request_id` |
| `equipment_movement_import` | `write` | `classic` | `/b/anor/mxsx/mqpf/equipment_movement$import` | `none` | `officially_documented` | `equipment_movement` |
| `equipment_movement_status_change` | `destructive` | `classic` | `/b/anor/mxsx/mqpf/equipment_movement$change_status` | `none` | `officially_documented` | `equipment_movement` |
| `equipment_request_import` | `write` | `classic` | `/b/anor/mxsx/mqpf/equipment_request$import` | `none` | `officially_documented` | `equipment_request` |
| `equipment_request_status_change` | `destructive` | `classic` | `/b/anor/mxsx/mqpf/equipment_request$change_status` | `none` | `officially_documented` | `equipment_request` |
