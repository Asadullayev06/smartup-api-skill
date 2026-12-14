# SmartUp API Modules & Generations Overview

Source: [api.greenwhite.uz](https://api.greenwhite.uz/) (Documentation release `21.09.2026`)

## Endpoint inventory by official folder (`97` endpoints, all `POST`)
| Official Group | Count | Read | Write | Destructive | Notes |
| --- | ---: | ---: | ---: | ---: | --- |
| Documents / Sale | 10 | 5 | 4 | 1 | Orders, status change, logistics/marking attach, returns, visits |
| Documents / Warehouse | 20 | 9 | 9 | 2 | Movements (`mfm`/`mkw`), stocktaking, write-off, receipts, purchases, extra cost, warehouses, disaggregation |
| Documents / Finance | 7 | 3 | 3 | 1 | Client payments (`cashin`), offsetting cancel, cash & bank operations |
| Documents / Equipment | 7 | 3 | 2 | 2 | Equipment movement/request/status/balance |
| Documents / Logistics | 4 | 1 | 2 | 1 | Trip import/export, attach/detach cash register |
| Documents / Manufacturing | 1 | 0 | 1 | 0 | Initial manufacture balance import |
| Documents / Payroll | 1 | 0 | 1 | 0 | Payroll book import |
| References | 27 | 13 | 14 | 0 | Inventory, prices, price types, services, groups, producers, photos, legal/natural persons, rooms, robots, contracts, return reasons |
| Merchandising | 5 | 5 | 0 | 0 | Displays, planned visits, planograms, price tags, shelf shares |
| Balance | 2 | 2 | 0 | 0 | Warehouse stock balance (`balance$export`, `balance$export_two`) |
| API v2 (List) | 9 | 9 | 0 | 0 | Incremental cursor-sync feeds (`$list`) for orders, order products, inventory, persons, groups, types |
| API v2 (Sale) | 4 | 4 | 0 | 0 | `action:export`, `reconciliation_acts:export`, `inventory_balance:export`, `v3/tdeal/order$export` |

## API generations & critical quirks
1. **Classic (`/b/trade/txs/...`, `/b/anor/mxsx/...`):** Body filters, no cursor pagination; returns `{<entity>[], limits}` on exports and `{successes[], errors[], limits}` on imports.
2. **API v2 List (`$list`):** Uses HTTP headers `cursor` and `limit` (up to `1000`), ascending `modified_id` order, stops when `meta.next_cursor == "-1"`. Does not return `limits`.
3. **API v2 Export (`:export`, `price_type$export`, `product_price$export`):** `price_type$export` returns `{count, data}`; `product_price$export` returns `{inventory}` despite its `/api/v2/` path.
4. **API v3 (`order$export`):** Uses `page_number` in the JSON body (`100` orders/page) and returns `{order[], metadata, limits}`.
5. **Known pitfalls:**
   - **External access flag exemptions:** 13 endpoints skip the external-access check; `mr/inventory` and `mkf/product_price` block fixed login lists even when flagged (`API-D07`). Role-level `403`s also occur on specific endpoints (e.g., `return_reason$export`, `v3/tdeal/order$export`).
   - **Duplicate detection:** Without `external_id` or internal ID, company mode (`Error`/`Skip`/`Update`) applies; `Skip` omits duplicates from both `successes[]` and `errors[]`.
   - **All-or-nothing imports:** `logistics$attach_cash_register`, `logistics$detach_cash_register`, `cashin$offsetting_cancel`, and `order$import_order_marking_codes` roll back as a single transaction; most other imports commit row by row.
   - **`project_code` behavior (`API-D01`):** Live probes confirmed Trade accounts require `project_code=trade` even on `/b/anor/...` routes; sending `project_code=anor` returned `401`.
   - **Numeric-string serialization (`API-D11`):** Live probes confirmed `count`, `limits.*`, and `$list` `*_id` fields return as JSON strings (and `""` when `has_limit="N"`).
