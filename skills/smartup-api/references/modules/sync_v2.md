# SmartUp API Module Reference: `sync_v2`

Generated from `catalog/catalog.json` (`9` operations, all HTTP `POST`, `enabled: false`).
Use `scripts/search_api.py --show <operation_id>` for full field schemas.

| Operation ID | Risk | Gen | Path | Pagination | Status | Key Params |
| --- | --- | --- | --- | --- | --- | --- |
| `v2_inventory_list` | `read` | `v2-list` | `/b/anor/api/v2/mr/inventory$list` | `cursor-headers` | `officially_documented` | `product_ids` |
| `v2_legal_person_list` | `read` | `v2-list` | `/b/anor/api/v2/mr/legal_person$list` | `cursor-headers` | `officially_documented` | `person_ids` |
| `v2_natural_person_list` | `read` | `v2-list` | `/b/anor/api/v2/mr/natural_person$list` | `cursor-headers` | `officially_documented` | `person_ids` |
| `v2_order_list` | `read` | `v2-list` | `/b/anor/api/v2/mdeal/order$list` | `cursor-headers` | `officially_documented` | `deal_ids`, `begin_deal_month`, `end_deal_month` |
| `v2_order_products_list` | `read` | `classic` | `/b/anor/api/v2/mdeal/order$list_products` | `none` | `officially_documented` | `deal_ids`, `include_markings` |
| `v2_person_group_list` | `read` | `v2-list` | `/b/anor/api/v2/mr/person_group$list` | `cursor-headers` | `officially_documented` | `person_group_ids` |
| `v2_person_type_list` | `read` | `v2-list` | `/b/anor/api/v2/mr/person_type$list` | `cursor-headers` | `officially_documented` | `person_group_ids` |
| `v2_product_group_list` | `read` | `v2-list` | `/b/anor/api/v2/mr/product_group$list` | `cursor-headers` | `officially_documented` | `product_group_ids` |
| `v2_product_type_list` | `read` | `v2-list` | `/b/anor/api/v2/mr/product_type$list` | `cursor-headers` | `officially_documented` | `product_type_ids` |
