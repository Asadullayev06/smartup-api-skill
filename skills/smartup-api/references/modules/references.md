# SmartUp API Module Reference: `references`

Generated from `catalog/catalog.json` (`27` operations, all HTTP `POST`, `enabled: false`).
Use `scripts/search_api.py --show <operation_id>` for full field schemas.

| Operation ID | Risk | Gen | Path | Pagination | Status | Key Params |
| --- | --- | --- | --- | --- | --- | --- |
| `contract` | `read` | `classic` | `/b/anor/mxsx/mkf/contract$export` | `none` | `officially_documented` | `filial_codes`, `filial_code`, `code`, `contract_id` |
| `inventory` | `read` | `classic` | `/b/anor/mxsx/mr/inventory$export` | `none` | `officially_documented` | `code`, `begin_created_on`, `end_created_on`, `begin_modified_on` |
| `legal_person` | `read` | `classic` | `/b/anor/mxsx/mr/legal_person$export` | `none` | `officially_documented` | `rooms`, `code`, `filial_code`, `state` |
| `natural_person` | `read` | `classic` | `/b/anor/mxsx/mr/natural_person$export` | `none` | `officially_documented` | `rooms`, `code`, `begin_created_on`, `end_created_on` |
| `persons_group_export` | `read` | `classic` | `/b/anor/mxsx/mr/person_group$export` | `none` | `officially_documented` | `code`, `begin_created_on`, `end_created_on`, `begin_modified_on` |
| `price_type` | `read` | `v2-export` | `/b/anor/api/v2/mkr/price_type$export` | `offset-limit` | `officially_documented` | `column_list`, `limit`, `offset` |
| `producer` | `read` | `classic` | `/b/anor/mxsx/mr/producer$export` | `none` | `officially_documented` | `person_code`, `begin_created_on`, `end_created_on`, `begin_modified_on` |
| `product_group` | `read` | `classic` | `/b/anor/mxsx/mr/product_group$export` | `none` | `officially_documented` | `code`, `begin_created_on`, `end_created_on`, `begin_modified_on` |
| `product_price` | `read` | `v2-export` | `/b/anor/api/v2/mkf/product_price$export` | `none` | `officially_documented` | `price_type_codes` |
| `return_reason_export` | `read` | `classic` | `/b/anor/mxsx/mdeal/return_reason$export` | `none` | `officially_documented` | `code`, `return_reason_id`, `begin_created_on`, `end_created_on` |
| `robot_export` | `read` | `classic` | `/b/anor/mxsx/mrf/robot$export` | `none` | `officially_documented` | `robot_id`, `code`, `begin_created_on`, `end_created_on` |
| `room` | `read` | `classic` | `/b/anor/mxsx/mrf/room$export` | `none` | `officially_documented` | `code`, `begin_created_on`, `end_created_on`, `begin_modified_on` |
| `service_export` | `read` | `classic` | `/b/anor/mxsx/mr/service$export` | `none` | `officially_documented` | `code`, `begin_created_on`, `end_created_on`, `begin_modified_on` |
| `contract_import` | `write` | `classic` | `/b/anor/mxsx/mkf/contract$import` | `none` | `officially_documented` | `contract` |
| `inventory_import` | `write` | `classic` | `/b/anor/mxsx/mr/inventory$import` | `none` | `officially_documented` | `inventory` |
| `inventory_price_import` | `write` | `v2-export` | `/b/anor/api/v2/mkf/product_price$import` | `none` | `officially_documented` | `inventory` |
| `legal_person_import` | `write` | `classic` | `/b/anor/mxsx/mr/legal_person$import` | `none` | `officially_documented` | `legal_person` |
| `natural_persons_import` | `write` | `classic` | `/b/anor/mxsx/mr/natural_person$import` | `none` | `officially_documented` | `natural_person` |
| `persons_group_import` | `write` | `classic` | `/b/anor/mxsx/mr/person_group$import` | `none` | `officially_documented` | `person_group` |
| `price_type_import` | `write` | `v2-export` | `/b/anor/api/v2/mkr/price_type$import` | `none` | `officially_documented` | `price_type` |
| `producers_import` | `write` | `classic` | `/b/anor/mxsx/mr/producer$import` | `none` | `officially_documented` | `producer` |
| `product_group_import` | `write` | `classic` | `/b/anor/mxsx/mr/product_group$import` | `none` | `officially_documented` | `product_group` |
| `product_photo_import` | `write` | `classic` | `/b/anor/mxsx/mr/product_photo$import` | `none` | `officially_documented` | `(root)` |
| `return_reason_import` | `write` | `classic` | `/b/anor/mxsx/mdeal/return_reason$import` | `none` | `officially_documented` | `return_reason` |
| `robot_import` | `write` | `classic` | `/b/anor/mxsx/mrf/robot$import` | `none` | `officially_documented` | `robot` |
| `service_import` | `write` | `classic` | `/b/anor/mxsx/mr/service$import` | `none` | `officially_documented` | `service` |
| `workspaces_import` | `write` | `classic` | `/b/anor/mxsx/mrf/room$import` | `none` | `officially_documented` | `room` |
