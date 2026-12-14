# SmartUp API Module Reference: `sales_v2`

Generated from `catalog/catalog.json` (`4` operations, all HTTP `POST`, `enabled: false`).
Use `scripts/search_api.py --show <operation_id>` for full field schemas.

| Operation ID | Risk | Gen | Path | Pagination | Status | Key Params |
| --- | --- | --- | --- | --- | --- | --- |
| `v2_action_export` | `read` | `v2-export` | `/b/anor/api/v2/mcg/action:export` | `offset-limit` | `officially_documented` | `limit`, `offset` |
| `v2_inventory_balance_export` | `read` | `v2-export` | `/b/anor/api/v2/mkw/inventory_balance:export` | `none` | `officially_documented` | `warehouse_code`, `inventory_kind` |
| `v2_order_v3_export` | `read` | `v3` | `/b/trade/api/v3/tdeal/order$export` | `page-number` | `officially_documented` | `filial_code`, `filial_codes`, `client_codes`, `external_id` |
| `v2_reconciliation_act_export` | `read` | `v2-export` | `/b/anor/api/v2/mkr/reconciliation_acts:export` | `none` | `officially_documented` | `person_code`, `currency_code`, `begin_date`, `end_date` |
