# SmartUp Business Terminology, Application Usage & Workflows

This reference works **offline without API credentials, Python, or MCP access**. It explains SmartUp's domain model, business terminology, and operational workflows for users, analysts, and integration architects.

## 1. Core Business Entities & Terminology

| SmartUp Term | API Entity / Module | Meaning & Operational Role |
| --- | --- | --- |
| **Filial (Organization / Branch)** | `filial_id`, `filial_code`, `subfilial_code` | Legal entity or operating branch. Every operational document (`order`, `cashin`, `movement`) belongs to a branch; head-office credentials can view multiple branches unless isolated. |
| **Room (Workspace / Sales Channel)** | `mrf/room` (`room_id`, `room_code`) | Commercial workspace grouping sales reps (`robot`), warehouses, price types, and customer assignments (e.g., Van Selling vs Pre-Selling vs HoReCa). |
| **Robot (Agent / Position)** | `mrf/robot` (`robot_id`, `robot_code`) | Logical sales representative / merchandiser / van-selling position assigned to rooms and roles, decoupling historical documents from staff turnover. |
| **Legal & Natural Persons** | `mr/legal_person`, `mr/natural_person` | B2B companies (with TIN/bank accounts) and individual/retail outlets, segmented via `person_group` and `person_type` and linked to `rooms[]` and `delivery_addresses[]`. |
| **Inventory & Product Groups** | `mr/inventory`, `mr/product_group`, `mr/product_type` | SKUs (`product_id`, `product_code`, `product_barcode`), unit conversions (`measure_id`), hierarchical categories, and `inventory_kind` (`G` goods, `M` materials, etc.). |
| **Price Types & Product Prices** | `mkr/price_type`, `mkf/product_price` | Named price lists (`code`, `currency_code`, `with_card`) and SKU-level prices (`price_type_code`, `card_code`, `price`). |
| **Deal / Order** | `tdeal/order`, `mdeal/order$list` | Primary sales document progressing through SmartUp statuses (Draft/New -> Booked/Reserved -> Shipped/Delivered -> Completed or Cancelled/Archived). |
| **Visit & Merchandising** | `tvt/visit`, `displays`, `planograms`, `price_tags`, `shelf_shares` | Field-rep store visits (planned vs unplanned, GPS start/end, stock checks, display/planogram compliance, shelf-share audits). |
| **Warehouse Documents** | `mkw/input`, `mkw/purchase`, `mkw/movement`, `mfm/movement`, `mkw/stocktaking`, `mkw/writeoff` | Supplier receipts, procurement, internal and cross-filial transfers, physical inventory counts, and stock write-offs. |
| **Finance & Reconciliation** | `tcs/cashin`, `mkcs/cash_operation`, `mkcs/bank_operation`, `mkr/reconciliation_acts` | Customer receipts (`cashin`), AR/AP offsetting (`offsetting_cancel`), cashbox/bank movements, and counterparty reconciliation statements. |
| **Marking Codes (DataMatrix)** | `mdeal/marking_code`, `mkw/marking_disaggregation` | Track-and-trace serialization codes attached to order lines, warehouse receipts, and disaggregation events. |

## 2. Standard End-to-End Business Workflows

### Order-to-Cash (O2C)
1. **Master data setup:** Sync `room` -> `robot` -> `legal_person`/`natural_person` -> `contract` -> `inventory` -> `price_type` -> `product_price`.
2. **Order capture:** Sales rep or external B2B portal creates order via `order$import` with `room_code`, `robot_code`, `sales_manager_code`, `person_code`, `currency_code`, `order_products[]`, and idempotent `external_id`.
3. **Fulfillment & logistics:** Optional trip/route assignment (`logistics$import`), fiscal cash register binding, status transition (`order$change_status`), and marking code attachment (`order$import_order_marking_codes`).
4. **Settlement & returns:** Customer payment via `cashin$import` (or `return$import` for returned goods) and verification via `reconciliation_acts:export`.

### Procure-to-Pay & Warehouse Control
1. **Procurement:** Record vendor purchase (`purchase$import`) and warehouse receipt (`input$import`), allocating landed costs (`extra_cost$import`).
2. **Transfers & adjustments:** Move stock internally (`mkw/movement$import`) or across branches (`mfm/movement$import` + status change), reconcile physical counts (`stocktaking$import`), and record shrinkage/damage (`writeoff$import`).
3. **Stock visibility:** Read balances via `mkw/balance$export` (quantity), `balance$export_two` (by currency), or `api/v2/mkw/inventory_balance:export` (by warehouse).

## 3. Operational Troubleshooting Guide

| Symptom | Likely SmartUp Cause | Safe Resolution |
| --- | --- | --- |
| HTTP `401` on `/b/anor/...` route | `project_code` set to `anor` for a `trade`-licensed user | Use the documented `project_code` (`trade` for Trade tenants) rather than inferring from `/b/<segment>/`. |
| HTTP `403` or localized access-denied text | User lacks External API Access flag or endpoint is on restricted login list (`API-D07`) | Enable external API access in SmartUp Admin for the integration role; confirm endpoint permissions. |
| HTTP `200` with `error_code` or plain text | SmartUp application-layer validation or permission error (`API-D09`) | Parse body for `error_code`/`error`/`errors[]` and non-JSON text; never treat HTTP `200` alone as success. |
| Empty `order$export` despite existing orders | Silent 30-day `modified_on` default window (`API-D05`) or wrong date format | Pass explicit `begin_deal_date`/`end_deal_date` or `begin_modified_on`/`end_modified_on` matching exact `dd.mm.yyyy` vs `hh24:mi:ss` contract. |
| Multi-branch rows returned for single `external_id` | Head-organization session ignores `external_id` filter (`API-D06`) | Query with branch-scoped `filial_id` and assert single-org `filial_id` / `filial_code` in returned rows. |
| `order$import` returns fewer items in `successes + errors` | Company duplicate mode is `Skip` (`API-D09`) | Check `external_id` via read-back (`order$export` / `order$list`) before retrying. |
| `count` or `*_id` fails strict integer parsing | SmartUp Oracle/Biruni JSON serializes counters and IDs as strings (`API-D11`) | Parse numeric strings safely (`Decimal` / `str`) instead of assuming raw JSON numbers. |
