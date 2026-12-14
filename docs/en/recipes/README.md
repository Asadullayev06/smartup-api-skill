# SmartUp Integration Recipes (`14` Engineering Guides)

> [!IMPORTANT]
> **Verification Status Notice:** All `14` recipes below are **Documented Designs** compiled from official [api.greenwhite.uz](https://api.greenwhite.uz/) (`21.09.2026`) contracts and repository discrepancy audits (`catalog/findings.json`). Live SmartUp probing remains suspended (`ORG-INC-FD98750B16B3`); only `8` reference reads have historical sampled response checks. Validate every payload against your target tenant with bounded mock/sandbox tests before production deployment.

## Recipe Index

| # | Recipe | Primary Operation IDs | Status Label | Reference App Link |
| ---: | --- | --- | --- | --- |
| 1 | Full Product Synchronization | `inventory`, `product_group`, `producer` | Documented Design | App B (`price_monitor`) |
| 2 | Incremental Product Synchronization | `v2_inventory_list`, `v2_product_group_list`, `v2_product_type_list` | Documented Design | App C (`postgres_sync`) |
| 3 | Price Monitoring | `price_type`, `product_price`, `v2_action_export` | Documented Design (`price_type`/`product_price` sampled) | App B (`price_monitor`) |
| 4 | Stock Balance Synchronization | `balance`, `inventory_balance_export_by_currency`, `v2_inventory_balance_export`, `warehouse_export` | Documented Design | — |
| 5 | Sales Export Synchronization | `v2_order_list`, `v2_order_products_list`, `v2_order_v3_export`, `order_export` | Documented Design (`v2_order_list` incident paused) | App C (`postgres_sync`) |
| 6 | Customer Master-Data Sync | `v2_legal_person_list`, `v2_natural_person_list`, `legal_person`, `natural_person`, `persons_group_export` | Documented Design (`v2_*_list` sampled) | — |
| 7 | Financial Reporting | `cashin`, `v2_reconciliation_act_export`, `cash_operations_export`, `bank_statements_export` | Documented Design | — |
| 8 | Order Preparation (Write-Disabled) | `order_import`, `order_change_status`, `order_attach_marking_codes` | Documented Design (**Write Disabled**) | `codegen.py` |
| 9 | Multi-Branch Reporting | `v2_order_list`, `warehouse_export`, `room`, `robot_export`, `contract` | Documented Design | — |
| 10 | Excel Export Pipeline | `inventory`, `product_price`, `order_export`, `balance` | Documented Design | App B reports |
| 11 | PostgreSQL Integration | `v2_inventory_list`, `v2_legal_person_list`, `v2_order_list`, `balance` | Documented Design | App C (`postgres_sync`) |
| 12 | ERP and CRM Integration | `order_export`, `order_import`, `legal_person`, `legal_person_import`, `contract`, `cashin` | Documented Design | App C (`postgres_sync`) |
| 13 | API Host Migration (`2026-12-19`) | All `97` documented operations (`https://app-api.smartup.online`) | Documented Design + Migration Tooling | `smartup.migration` |
| 14 | Error Recovery & Reconciliation | `order_export`, `return_export`, `v2_reconciliation_act_export`, `balance` | Documented Design | `REJECT->OWNER->FIX->REPLAY` |

## Detailed Guides

- **[Core Sync Recipes (1–7)](core-sync-recipes.md)** — Full & incremental products, prices, stock balance, sales export, customer MDM, and financial reporting.
- **[Workflow & Platform Recipes (8–14)](workflow-and-platform-recipes.md)** — Order preparation, multi-branch reporting, Excel export, PostgreSQL ETL, ERP/CRM integration, `2026-12-19` host migration, and error recovery/reconciliation.
