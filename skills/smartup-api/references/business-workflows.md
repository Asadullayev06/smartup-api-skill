# SmartUp User Guide: Business Terminology, Modules & Workflows

This reference works **offline without API credentials, Python, or MCP access**. It helps SmartUp users, operations analysts, and ERP administrators understand modules, workflows, permissions, and troubleshooting.

## 1. Core Application Modules & Business Terminology

| SmartUp Term / Module | API Entity / Routes | Meaning & Operational Role |
| --- | --- | --- |
| **Filial (Organization / Branch)** | `filial_id`, `filial_code`, `subfilial_code` | Operating company or branch. Operational documents (`order`, `cashin`, `movement`) belong to a branch; head-office credentials can view multiple branches unless branch-restricted. |
| **Room (Workspace / Sales Channel)** | `mrf/room` (`room_id`, `room_code`) | Commercial workspace grouping reps (`robot`), warehouses, price types, and outlets (e.g., Van Selling, Pre-Selling, Key Account). |
| **Robot (Agent / Staff Unit)** | `mrf/robot` (`robot_id`, `robot_code`) | Logical rep/merchandiser/driver position decoupled from individual user turnover. |
| **Legal & Natural Persons** | `mr/legal_person`, `mr/natural_person` | B2B companies (legal entities) and individual/outlet counterparties categorized by `person_group` (`person_group_id`) and `person_type` (`person_type_id`), with `rooms[]` and delivery addresses. |
| **Contracts** | `mkf/contract` (`contract_id`, `contract_code`) | Commercial agreements governing customer credit, currency, and settlement tracking. |
| **Inventory & Product Groups** | `mr/inventory`, `mr/product_group`, `mr/product_type`, `mr/producer`, `mr/service` | SKUs (`product_id`, `product_code`, `product_barcode`), measures (`measure_id`), hierarchical categories, producers, non-stock services, and `inventory_kind` (`G` goods, `M` materials, etc.). |
| **Price Types & Product Prices** | `mkr/price_type`, `mkf/product_price` | Named price lists (`code`, `currency_code`, `price_type_kind`, `with_card`) and SKU prices (`price_type_code`, `card_code`, `price`). |
| **Warehouses & Stock Balances** | `mkw/warehouse`, `mkw/balance`, `api/v2/mkw/inventory_balance` | Physical/virtual storage locations and real-time or dated stock availability (`quant`, `balance$export_two` by currency, batch/card/expiry tracking). |
| **Sales Orders (Deals)** | `tdeal/order`, `mdeal/order$list`, `v3/tdeal/order$export` | Customer sales orders moving through SmartUp lifecycle statuses (`D`, `B#N`..`B#V`, `A`, `C`). |
| **Returns** | `mdeal/return`, `mdeal/return_reason` | Customer sales returns linked to original deals or standalone invoices with documented reason codes. |
| **Visits & Merchandising** | `tvt/visit`, `displays`, `planograms`, `price_tags`, `shelf_shares` | Field-rep store visits (GPS, comments, photos), planned schedules, display/planogram compliance, price-tag checks, and shelf-share audits. |
| **Warehouse Operations** | `mkw/input`, `mkw/purchase`, `mkw/movement`, `mfm/movement`, `mkw/stocktaking`, `mkw/writeoff`, `mkw/return_to_supplier`, `mkw/extra_cost` | Receipts to warehouse, supplier purchases, internal & cross-filial transfers, physical inventory counts, write-offs, vendor returns, and landed-cost allocation. |
| **Payments & Reconciliation** | `tcs/cashin`, `mkcs/cash_operation`, `mkcs/bank_operation`, `mkr/reconciliation_acts`, `tdeal/offsetting_cancel` | Customer cash/card receipts (`cashin`), cashbox & bank operations, counterparty reconciliation statements (`opening/document_list/ending`), and payment offsetting cancellations. |
| **Logistics & Fiscal Cash Registers** | `tdeal/logistics` | Delivery trip assembly, shipping assignments (`logistics$import`/`$export`), and cash-register attach/detach lifecycle (`$attach_cash_register`, `$detach_cash_register`). |
| **Promotions, Marking & Manufacturing** | `mcg/action:export`, `mdeal/marking_code`, `mkw/marking_disaggregation`, `mfg/init_manufacture_balance`, `mpr/book` | Promotional campaigns, DataMatrix marking codes & disaggregation, initial manufacturing balances, and payroll books. |

## 2. Key Operational Lifecycles

### Sales & Order Lifecycle
1. **Master data setup:** Configure `room` -> `robot` -> `legal_person`/`natural_person` -> `contract` -> `inventory` -> `price_type` -> `product_price`.
2. **Creation (`D` Draft / `B#N` New):** Capture orders via mobile SFA or ERP import (`order_import`) with `room_code`, `robot_code`, `sales_manager_code`, `person_code`, `currency_code`, `order_products[]`, and idempotent `external_id`.
3. **Execution & reservation (`B#E` Executing -> `B#W` Waiting to ship):** Inventory is booked; note that `mdeal/order$list` always returns booked orders with `#` sub-status (`B#N`, `B#E`, `B#W`, `B#S`, `B#V`), never plain `B`.
4. **Shipping & delivery (`B#S` Shipped -> `B#V` Delivered):** Assign delivery trips via `logistics$import`, attach marking codes (`order$import_order_marking_codes`), and update status via `order$change_status`.
5. **Completion or cancellation (`A` Archived / `C` Cancelled):** Finalize settlement via `cashin$import` or reverse goods via `return$import`.

### Warehouse & Inventory Availability
- **Inbound:** `purchase$import` + `input$import` + `extra_cost$import` add stock and allocate landed costs.
- **Movements:** Use `mkw/movement$import` inside a branch or `mfm/movement$import` + `mfm/movement$change_status` between branches.
- **Availability checks:** `mkw/balance$export` reports stock balances by warehouse (`warehouse_codes`) and card/expiry; `balance$export_two` splits balances by currency; `api/v2/mkw/inventory_balance:export` inspects warehouse balances by `inventory_kind`.
- **Adjustments:** Physical counts (`stocktaking$import`), shrinkage/write-offs (`writeoff$import`), supplier returns (`return_to_supplier$import`), and DataMatrix unit splitting (`marking_disaggregation$import`).

### Prices, Customers, Payments & Returns
- **Pricing:** Always define price types (`mkr/price_type`) before loading SKU prices (`mkf/product_price`). Company-level `with_card` settings determine whether card-specific prices are allowed.
- **Local-code mode:** When `use_local_code` is enabled on a SmartUp company, `product_code`, `person_code`, `sales_manager_code`, `expeditor_code`, and related integration codes resolve per-branch rather than globally across the holding.
- **Financials:** Track customer inflows with `tcs/cashin` (`$import`/`$export`/`$change_status`), treasury movements with `cash_operation` / `bank_operation`, and verify counterparty running balances with `reconciliation_acts:export`.

## 3. Permissions & Access Controls

- **External API Access Flag:** Most endpoints reject valid Basic Auth credentials with `403` / access denied unless SmartUp Admin enables external API access for both the **company** and **user account** (`guide/external-access-restriction`).
- **Endpoint-specific login restrictions:** `mr/inventory`, `mkf/product_price`, and `mdeal/order$list` enforce additional restricted-login blocks on certain integration usernames.
- **Auth scheme restrictions:** API v2 `$list` endpoints strictly require Basic Auth API tokens (`BR`/`BS`), rejecting web session cookies.
- **Branch vs Head-Org sessions:** Head-organization logins can see multiple assigned branches unless scoped; branch logins can operate only within their own assigned `filial_id`.

## 4. Operational Troubleshooting Guide

| Symptom | Likely SmartUp Cause | Safe Resolution |
| --- | --- | --- |
| HTTP `401` on `/b/anor/...` route | `project_code` set to `anor` for a `trade`-licensed user (`API-D02`) | Use the documented `project_code` (`trade` for Trade tenants) rather than inferring from `/b/<segment>/`. |
| HTTP `403` or localized access-denied text | User lacks External API Access flag or login is restricted (`API-D07`) | Enable external API access in SmartUp Admin for the designated integration user. |
| HTTP `200` with `error_code` or HTML/text | SmartUp application-layer validation or permission error (`API-D09`) | Parse body for `error_code`/`error`/`errors[]` and non-JSON text; never treat HTTP `200` alone as success. |
| Empty `order$export` despite existing orders | Silent 30-day `modified_on` default window (`API-D05`) or wrong date format | Pass explicit `begin_deal_date`/`end_deal_date` or `begin_modified_on`/`end_modified_on` matching the endpoint's exact `dd.mm.yyyy` vs `hh24:mi:ss` format. |
| Multi-branch rows returned on `$list` or export | Head-org session ignores single `external_id` filter (`API-D06`), or `v2_order_list` streams all company filials | Use branch-restricted integration accounts and validate row-level `filial_id` / `filial_code` on every response. |
| `order$import` omits skipped rows from response | Company duplicate detection mode is `Skip` (`API-D09`) | Read back via `external_id` (`order$export`) before assuming success or retrying. |
| `count` or `*_id` fails integer parsing | Oracle/Biruni serializes numeric counters & v2 `$list` IDs as strings (`API-D11`) | Preserve identifiers as strings (keeping leading zeros) and parse monetary amounts with `Decimal`. |
| `v2_person_type_list` filter returns wrong rows | Known server bug (`API-D10` / portal): `person_group_ids` matches `person_type_id` | Omit filter or pass `person_type_id` values and filter client-side. |

## 5. Product Suite, Offline Mobile Sync & Extended Knowledge Modules

- **Suite modules (`smartup24.com`):** **SmartUp SFA** (field sales, MML, OSA/OOS, visits), **SmartUp DMS** (warehouses, movements, purchasing, FEFO, fleet logistics), **SmartUp FIN** (cash-in, bank, reconciliation acts, debt), **SmartUp B2B Marketplace** (downstream orders), and **SmartUp POS** (retail fiscal checkout & `DataMatrix` marking).
- **Offline mobile sync & error discipline (`smartup24.com/en/platform/integrations/`):** Mobile apps queue offline transactions locally and sync on reconnect; integration errors should follow `REJECT -> OWNER -> FIX -> REPLAY` with idempotent `external_id` keys.
- **Full repository guides (when working in repo):** See `docs/en/user-guide/` (`README.md`, `org-products-pricing.md`, `orders-warehouse-logistics.md`, `finance-mobile-errors.md`) for module-by-module prerequisites, status transitions, roles, and troubleshooting.

## 6. EN / RU / UZ Terminology Quick Reference

| Concept | English | Russian (Cyrillic / Translit) | Uzbek |
| --- | --- | --- | --- |
| Stock balance | stock balance | остаток (`ostatok`) | ombor qoldig'i (`qoldiq`) |
| Warehouse | warehouse | склад (`sklad`) | ombor |
| Customer return | return | возврат (`vozvrat`) | qaytarish (`qaytish`) |
| Purchase | purchase | закупка (`zakupka`) | xarid (`kirim`) |
| Sales order | order | заказ (`zakaz`) | buyurtma |
| Price / Promo | price / discount (`action_margins`) | цена / акция (`cena` / `akciya`) | narx / aksiya |

- **Known timeout troubleshooting (`HTTP 500`):** Narrow `cashin` or `visit$export` queries to explicit `1`-day bounds and single `filial_id` rather than auto-retrying unbounded payloads.


