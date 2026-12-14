# Request Contract Change Ledger (F47: `1,366` → `1,224` Fields)

Traceable audit comparing Phase 0.3 baseline (`main`: `1366` request fields) against Phase 1 (`1224` request fields).

## Classification Summary

| Classification | Count | Explanation |
| --- | ---: | --- |
| `duplicate_removed` | 140 | False root-level `official_table_only` duplicates removed because container scoping correctly bound those parameters inside their nested arrays (`order_products`, `return_products`, `movement_items`, `purchase_items`, `writeoff_items`, etc.). |
| `renamed_to_match_official` | 2 | Cleaned trailing `**` footnote markers on `order_export` (`begin_modified_on`, `end_modified_on`). |
| `unresolved` | 0 | Zero parameters dropped without nested equivalent. |

## Operation-by-Operation Summary (`19` Operations)

| Operation ID | Risk | Old Count | New Count | Delta | Required Root Before → After |
| --- | --- | ---: | ---: | ---: | --- |
| `bank_statements_import` | `write` | 28 | 26 | -2 | `bank_operation` → `bank_operation` |
| `cash_operations_import` | `write` | 24 | 22 | -2 | `cash_operation` → `cash_operation` |
| `cross_organizational_movement_import` | `write` | 61 | 45 | -16 | `movement, from_inventory_kind, product_code, quantity` → `movement` |
| `equipment_movement_import` | `write` | 20 | 17 | -3 | `equipment_movement, equipment_code, serial_number` → `equipment_movement` |
| `equipment_request_import` | `write` | 25 | 22 | -3 | `equipment_request, equipment_code` → `equipment_request` |
| `extra_cost_import` | `write` | 31 | 26 | -5 | `extra_cost, product_code, quantity, price` → `extra_cost` |
| `internal_movement_import` | `write` | 39 | 27 | -12 | `movement, product_code, inventory_kind, quantity, marking_code` → `movement` |
| `inventory_price_import` | `write` | 11 | 7 | -4 | `inventory, price_type_code` → `inventory` |
| `logistics_import` | `write` | 11 | 10 | -1 | `logistics, deal_id` → `logistics` |
| `order_export` | `read` | 21 | 19 | -2 | `—` → `—` |
| `order_import` | `write` | 98 | 79 | -19 | `order, product_code, order_quant, product_price, inventory_kind, price_type_code` → `order` |
| `payroll_book_import` | `write` | 15 | 13 | -2 | `book, employee, amount` → `book` |
| `purchase_import` | `write` | 49 | 35 | -14 | `purchase, product_code, quantity, price` → `purchase` |
| `receipts_to_warehouse_import` | `write` | 23 | 17 | -6 | `input, purchase_id, purchase_item_id, quantity, marking_code` → `input` |
| `return_import` | `write` | 62 | 47 | -15 | `return, product_code, return_quant, product_price` → `return` |
| `return_to_suppliers_import` | `write` | 51 | 35 | -16 | `return, product_code, quantity, price` → `return` |
| `stocktaking_import` | `write` | 32 | 23 | -9 | `stocktaking, product_code, inventory_kind` → `stocktaking` |
| `warehouse_import` | `write` | 26 | 25 | -1 | `warehouse, room_code` → `warehouse` |
| `write_off_import` | `destructive` | 33 | 23 | -10 | `writeoff, product_code, inventory_kind, quantity, marking_code` → `writeoff` |

All `142` field transitions are recorded individually in [request_contract_change_ledger.json](../../catalog/request_contract_change_ledger.json). All `2,136` `unknown` response-presence fields remain untouched.
