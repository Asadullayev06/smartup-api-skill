# Searchable SmartUp API Operation Index (98 Operations)

Generated offline from canonical `catalog/catalog.json` (`21.09.2026`).
All official endpoints (`97`) use HTTP `POST` (`54` read, `35` write, `8` destructive); `staff_export` is `unsupported`. All operations remain `enabled: false`.

Search interactively in EN/RU/UZ offline:
```bash
python skills/smartup-api/scripts/search_api.py --query "заказ" --risk read
```

| ID | Module | Risk | API Gen | Path | Pagination | Status | Live Sampled |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `equipment_movement_status_change` | `equipment` | `destructive` | `classic` | `/b/anor/mxsx/mqpf/equipment_movement$change_status` | `none` | `officially_documented` | no |
| `equipment_request_status_change` | `equipment` | `destructive` | `classic` | `/b/anor/mxsx/mqpf/equipment_request$change_status` | `none` | `officially_documented` | no |
| `equipment_balance_export` | `equipment` | `read` | `classic` | `/b/trade/txs/tvt/equipment_balance$export_data` | `offset-limit` | `officially_documented` | no |
| `equipment_movement_export` | `equipment` | `read` | `classic` | `/b/anor/mxsx/mqpf/equipment_movement$export` | `default-30-day-window` | `officially_documented` | no |
| `equipment_request_export` | `equipment` | `read` | `classic` | `/b/anor/mxsx/mqpf/equipment_request$export` | `default-30-day-window` | `officially_documented` | no |
| `equipment_movement_import` | `equipment` | `write` | `classic` | `/b/anor/mxsx/mqpf/equipment_movement$import` | `none` | `officially_documented` | no |
| `equipment_request_import` | `equipment` | `write` | `classic` | `/b/anor/mxsx/mqpf/equipment_request$import` | `none` | `officially_documented` | no |
| `payments_from_clients_offsetting_cancel` | `finance` | `destructive` | `classic` | `/b/trade/txs/tcs/cashin$offsetting_cancel` | `none` | `officially_documented` | no |
| `bank_statements_export` | `finance` | `read` | `classic` | `/b/anor/mxsx/mkcs/bank_operation$export` | `none` | `officially_documented` | no |
| `cash_operations_export` | `finance` | `read` | `classic` | `/b/anor/mxsx/mkcs/cash_operation$export` | `none` | `officially_documented` | no |
| `cashin` | `finance` | `read` | `classic` | `/b/trade/txs/tcs/cashin$export` | `none` | `officially_documented` | no |
| `bank_statements_import` | `finance` | `write` | `classic` | `/b/anor/mxsx/mkcs/bank_operation$import` | `none` | `officially_documented` | no |
| `cash_operations_import` | `finance` | `write` | `classic` | `/b/anor/mxsx/mkcs/cash_operation$import` | `none` | `officially_documented` | no |
| `payments_from_clients_import` | `finance` | `write` | `classic` | `/b/trade/txs/tcs/cashin$import` | `none` | `officially_documented` | no |
| `balance` | `inventory` | `read` | `classic` | `/b/anor/mxsx/mkw/balance$export` | `none` | `officially_documented` | no |
| `inventory_balance_export_by_currency` | `inventory` | `read` | `classic` | `/b/anor/mxsx/mkw/balance$export_two` | `none` | `officially_documented` | no |
| `logistics_detach_cash_register` | `logistics` | `destructive` | `classic` | `/b/trade/txs/tdeal/logistics$detach_cash_register` | `none` | `officially_documented` | no |
| `logistics` | `logistics` | `read` | `classic` | `/b/trade/txs/tdeal/logistics$export` | `none` | `officially_documented` | no |
| `logistics_attach_cash_register` | `logistics` | `write` | `classic` | `/b/trade/txs/tdeal/logistics$attach_cash_register` | `none` | `officially_documented` | no |
| `logistics_import` | `logistics` | `write` | `classic` | `/b/trade/txs/tdeal/logistics$import` | `none` | `officially_documented` | no |
| `init_manufacture_balance_import` | `manufacturing` | `write` | `classic` | `/b/anor/mxsx/mfg/init_manufacture_balance$import` | `none` | `officially_documented` | no |
| `displays_export` | `merchandising` | `read` | `classic` | `/b/trade/txs/tvt/displays$export` | `none` | `officially_documented` | no |
| `planned_visits_export` | `merchandising` | `read` | `classic` | `/b/trade/txs/tvt/planned_visits$export` | `none` | `officially_documented` | no |
| `planograms_export` | `merchandising` | `read` | `classic` | `/b/trade/txs/tvt/planograms$export` | `none` | `officially_documented` | no |
| `price_tags_export` | `merchandising` | `read` | `classic` | `/b/trade/txs/tvt/price_tags$export` | `none` | `officially_documented` | no |
| `shelf_shares_export` | `merchandising` | `read` | `classic` | `/b/trade/txs/tvt/shelf_shares$export` | `none` | `officially_documented` | no |
| `staff_export` | `organization` | `read` | `unknown` | `/b/anor/mxsx/mr/staff$export` | `unknown` | `unsupported` | no |
| `payroll_book_import` | `payroll` | `write` | `classic` | `/b/anor/mxsx/mpr/book$import` | `none` | `officially_documented` | no |
| `contract` | `references` | `read` | `classic` | `/b/anor/mxsx/mkf/contract$export` | `none` | `officially_documented` | no |
| `inventory` | `references` | `read` | `classic` | `/b/anor/mxsx/mr/inventory$export` | `none` | `officially_documented` | no |
| `legal_person` | `references` | `read` | `classic` | `/b/anor/mxsx/mr/legal_person$export` | `none` | `officially_documented` | no |
| `natural_person` | `references` | `read` | `classic` | `/b/anor/mxsx/mr/natural_person$export` | `none` | `officially_documented` | no |
| `persons_group_export` | `references` | `read` | `classic` | `/b/anor/mxsx/mr/person_group$export` | `none` | `officially_documented` | no |
| `price_type` | `references` | `read` | `v2-export` | `/b/anor/api/v2/mkr/price_type$export` | `offset-limit` | `officially_documented` | no |
| `producer` | `references` | `read` | `classic` | `/b/anor/mxsx/mr/producer$export` | `none` | `officially_documented` | no |
| `product_group` | `references` | `read` | `classic` | `/b/anor/mxsx/mr/product_group$export` | `none` | `officially_documented` | no |
| `product_price` | `references` | `read` | `v2-export` | `/b/anor/api/v2/mkf/product_price$export` | `none` | `officially_documented` | no |
| `return_reason_export` | `references` | `read` | `classic` | `/b/anor/mxsx/mdeal/return_reason$export` | `none` | `officially_documented` | no |
| `robot_export` | `references` | `read` | `classic` | `/b/anor/mxsx/mrf/robot$export` | `none` | `officially_documented` | no |
| `room` | `references` | `read` | `classic` | `/b/anor/mxsx/mrf/room$export` | `none` | `officially_documented` | no |
| `service_export` | `references` | `read` | `classic` | `/b/anor/mxsx/mr/service$export` | `none` | `officially_documented` | no |
| `contract_import` | `references` | `write` | `classic` | `/b/anor/mxsx/mkf/contract$import` | `none` | `officially_documented` | no |
| `inventory_import` | `references` | `write` | `classic` | `/b/anor/mxsx/mr/inventory$import` | `none` | `officially_documented` | no |
| `inventory_price_import` | `references` | `write` | `v2-export` | `/b/anor/api/v2/mkf/product_price$import` | `none` | `officially_documented` | no |
| `legal_person_import` | `references` | `write` | `classic` | `/b/anor/mxsx/mr/legal_person$import` | `none` | `officially_documented` | no |
| `natural_persons_import` | `references` | `write` | `classic` | `/b/anor/mxsx/mr/natural_person$import` | `none` | `officially_documented` | no |
| `persons_group_import` | `references` | `write` | `classic` | `/b/anor/mxsx/mr/person_group$import` | `none` | `officially_documented` | no |
| `price_type_import` | `references` | `write` | `v2-export` | `/b/anor/api/v2/mkr/price_type$import` | `none` | `officially_documented` | no |
| `producers_import` | `references` | `write` | `classic` | `/b/anor/mxsx/mr/producer$import` | `none` | `officially_documented` | no |
| `product_group_import` | `references` | `write` | `classic` | `/b/anor/mxsx/mr/product_group$import` | `none` | `officially_documented` | no |
| `product_photo_import` | `references` | `write` | `classic` | `/b/anor/mxsx/mr/product_photo$import` | `none` | `officially_documented` | no |
| `return_reason_import` | `references` | `write` | `classic` | `/b/anor/mxsx/mdeal/return_reason$import` | `none` | `officially_documented` | no |
| `robot_import` | `references` | `write` | `classic` | `/b/anor/mxsx/mrf/robot$import` | `none` | `officially_documented` | no |
| `service_import` | `references` | `write` | `classic` | `/b/anor/mxsx/mr/service$import` | `none` | `officially_documented` | no |
| `workspaces_import` | `references` | `write` | `classic` | `/b/anor/mxsx/mrf/room$import` | `none` | `officially_documented` | no |
| `order_change_status` | `sales` | `destructive` | `classic` | `/b/trade/txs/tdeal/order$change_status` | `none` | `officially_documented` | no |
| `marking_code_export` | `sales` | `read` | `classic` | `/b/anor/mxsx/mdeal/marking_code$export` | `offset-limit` | `officially_documented` | no |
| `order_export` | `sales` | `read` | `classic` | `/b/trade/txs/tdeal/order$export` | `default-30-day-window` | `officially_documented` | no |
| `return_export` | `sales` | `read` | `classic` | `/b/anor/mxsx/mdeal/return$export` | `none` | `officially_documented` | no |
| `visit_aggregated_export` | `sales` | `read` | `classic` | `/b/trade/txs/tvt/visit:aggregated_export` | `none` | `officially_documented` | no |
| `visit_export` | `sales` | `read` | `classic` | `/b/trade/txs/tvt/visit$export` | `none` | `officially_documented` | no |
| `order_attach_data` | `sales` | `write` | `classic` | `/b/trade/txs/tdeal/order$attach_data` | `none` | `officially_documented` | no |
| `order_attach_marking_codes` | `sales` | `write` | `classic` | `/b/anor/mxsx/mdeal/order$import_order_marking_codes` | `none` | `officially_documented` | no |
| `order_import` | `sales` | `write` | `classic` | `/b/trade/txs/tdeal/order$import` | `none` | `officially_documented` | no |
| `return_import` | `sales` | `write` | `classic` | `/b/anor/mxsx/mdeal/return$import` | `none` | `officially_documented` | no |
| `v2_action_export` | `sales_v2` | `read` | `v2-export` | `/b/anor/api/v2/mcg/action:export` | `offset-limit` | `officially_documented` | no |
| `v2_inventory_balance_export` | `sales_v2` | `read` | `v2-export` | `/b/anor/api/v2/mkw/inventory_balance:export` | `none` | `officially_documented` | no |
| `v2_order_v3_export` | `sales_v2` | `read` | `v3` | `/b/trade/api/v3/tdeal/order$export` | `page-number` | `officially_documented` | no |
| `v2_reconciliation_act_export` | `sales_v2` | `read` | `v2-export` | `/b/anor/api/v2/mkr/reconciliation_acts:export` | `none` | `officially_documented` | no |
| `v2_inventory_list` | `sync_v2` | `read` | `v2-list` | `/b/anor/api/v2/mr/inventory$list` | `cursor-headers` | `officially_documented` | no |
| `v2_legal_person_list` | `sync_v2` | `read` | `v2-list` | `/b/anor/api/v2/mr/legal_person$list` | `cursor-headers` | `officially_documented` | no |
| `v2_natural_person_list` | `sync_v2` | `read` | `v2-list` | `/b/anor/api/v2/mr/natural_person$list` | `cursor-headers` | `officially_documented` | no |
| `v2_order_list` | `sync_v2` | `read` | `v2-list` | `/b/anor/api/v2/mdeal/order$list` | `cursor-headers` | `officially_documented` | no |
| `v2_order_products_list` | `sync_v2` | `read` | `classic` | `/b/anor/api/v2/mdeal/order$list_products` | `none` | `officially_documented` | no |
| `v2_person_group_list` | `sync_v2` | `read` | `v2-list` | `/b/anor/api/v2/mr/person_group$list` | `cursor-headers` | `officially_documented` | no |
| `v2_person_type_list` | `sync_v2` | `read` | `v2-list` | `/b/anor/api/v2/mr/person_type$list` | `cursor-headers` | `officially_documented` | no |
| `v2_product_group_list` | `sync_v2` | `read` | `v2-list` | `/b/anor/api/v2/mr/product_group$list` | `cursor-headers` | `officially_documented` | no |
| `v2_product_type_list` | `sync_v2` | `read` | `v2-list` | `/b/anor/api/v2/mr/product_type$list` | `cursor-headers` | `officially_documented` | no |
| `cross_organizational_movement_status_change` | `warehouse` | `destructive` | `classic` | `/b/anor/mxsx/mfm/movement$change_status` | `none` | `officially_documented` | no |
| `marking_disaggregation` | `warehouse` | `destructive` | `classic` | `/b/anor/mxsx/mkw/marking_disaggregation$disaggregate` | `none` | `officially_documented` | no |
| `write_off_import` | `warehouse` | `destructive` | `classic` | `/b/anor/mxsx/mkw/writeoff$import` | `none` | `officially_documented` | no |
| `cross_organizational_movement_export` | `warehouse` | `read` | `classic` | `/b/anor/mxsx/mfm/movement$export` | `none` | `officially_documented` | no |
| `extra_cost_export` | `warehouse` | `read` | `classic` | `/b/anor/mxsx/mkw/extra_cost$export` | `default-30-day-window` | `officially_documented` | no |
| `internal_movement_export` | `warehouse` | `read` | `classic` | `/b/anor/mxsx/mkw/movement$export` | `none` | `officially_documented` | no |
| `purchase_export` | `warehouse` | `read` | `classic` | `/b/anor/mxsx/mkw/purchase$export` | `default-30-day-window` | `officially_documented` | no |
| `receipts_to_warehouse_export` | `warehouse` | `read` | `classic` | `/b/anor/mxsx/mkw/input$export` | `none` | `officially_documented` | no |
| `return_to_suppliers_export` | `warehouse` | `read` | `classic` | `/b/anor/mxsx/mkw/return$export` | `none` | `officially_documented` | no |
| `stocktaking_export` | `warehouse` | `read` | `classic` | `/b/anor/mxsx/mkw/stocktaking$export` | `none` | `officially_documented` | no |
| `warehouse_export` | `warehouse` | `read` | `classic` | `/b/anor/mxsx/mkw/warehouse$export` | `none` | `officially_documented` | no |
| `write_off_export` | `warehouse` | `read` | `classic` | `/b/anor/mxsx/mkw/writeoff$export` | `none` | `officially_documented` | no |
| `cross_organizational_movement_import` | `warehouse` | `write` | `classic` | `/b/anor/mxsx/mfm/movement$import` | `none` | `officially_documented` | no |
| `extra_cost_import` | `warehouse` | `write` | `classic` | `/b/anor/mxsx/mkw/extra_cost$import` | `none` | `officially_documented` | no |
| `internal_movement_import` | `warehouse` | `write` | `classic` | `/b/anor/mxsx/mkw/movement$import` | `none` | `officially_documented` | no |
| `purchase_import` | `warehouse` | `write` | `classic` | `/b/anor/mxsx/mkw/purchase$import` | `none` | `officially_documented` | no |
| `receipts_to_warehouse_import` | `warehouse` | `write` | `classic` | `/b/anor/mxsx/mkw/input$import` | `none` | `officially_documented` | no |
| `return_to_suppliers_import` | `warehouse` | `write` | `classic` | `/b/anor/mxsx/mkw/return$import` | `none` | `officially_documented` | no |
| `stocktaking_import` | `warehouse` | `write` | `classic` | `/b/anor/mxsx/mkw/stocktaking$import` | `none` | `officially_documented` | no |
| `warehouse_import` | `warehouse` | `write` | `classic` | `/b/anor/mxsx/mkw/warehouse$import` | `none` | `officially_documented` | no |
