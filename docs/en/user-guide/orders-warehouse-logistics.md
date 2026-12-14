# Orders, Procurement, Warehouse, Logistics & Merchandising

> Source basis: [smartup24.com/en/platform/sfa/](https://www.smartup24.com/en/platform/sfa/), [smartup24.com/en/platform/integrations/](https://www.smartup24.com/en/platform/integrations/), [api.greenwhite.uz](https://api.greenwhite.uz/) (`21.09.2026`), and `catalog/catalog.json`.

## 1. Sales Orders & Document Lifecycle (Order-to-Cash)

### Business Purpose
Govern sales deals from agent field order capture (`pre-selling` or `van-selling`) through warehouse reservation, fiscal/marking serialization, shipment, delivery confirmation, and return/cancellation handling.

### Prerequisites & Permissions
- Active `filial`, `room` (sales territory), `robot` (sales manager / agent), customer (`legal_person` or `natural_person`), `price_type`, active SKUs, and sufficient warehouse stock balance when advancing past draft/reservation.
- Fiscal/serialization roles when attaching `marking_codes` (`DataMatrix`) or assigning logistics cash registers.

### Document Status Lifecycle
```text
Draft ─▶ New ─▶ Executing / Reserved ─▶ Shipped ─▶ Delivered ─▶ Archived
                    │                      │
                    └──── Cancelled ◀──────┴── Return (`return$import` / `return$export`)
```
> Note: Exact status label codes depend on company deal-status configuration; external edits happen via `order_change_status` (`/b/trade/txs/tdeal/order$change_status`), while downstream ERP/BI feeds poll `v2_order_list` or `v3/tdeal/order$export` (`page_number` pagination) or `order_export` (30-day window guard).

### Related API Operations
| Stage | Read Operations | Write / Mutation Operations (Disabled in Alpha) |
| --- | --- | --- |
| Orders | `order_export`, `v2_order_list`, `v2_order_products_list`, `v2_order_v3_export`, `marking_code_export` | `order_import`, `order_change_status`, `order_attach_data`, `order_attach_marking_codes` |
| Sales Visits | `visit_export`, `visit_aggregated_export` (uses `DD/MM/YYYY` + `filial_id`) | — (documented as read-only) |
| Returns | `return_export`, `return_reason_export` | `return_import`, `return_reason_import` |

### Common Troubleshooting
- **Missing recent orders on `order_export`:** Silent `30`-day date window limit (`begin_deal_date` / `begin_modified_on`). Split ranges into chunks `<= 30` days (`API-D04`).
- **Reserved stock discrepancy:** Compare `balance` / `v2_inventory_balance_export` (`available` vs `booked`/`reserved` stock held by `New` or `Executing` deals).
- **Duplicate order prevention:** Always supply a unique caller `external_id` and respect company duplicate mode (`Error` / `Skip` / `Update`). Remember `Skip` silently omits skipped rows from both `successes[]` and `errors[]`!

---

## 2. Procurement & Supplier Management (Procure-to-Pay)

### Business Purpose
Record vendor purchase orders, incoming supplier deliveries into destination warehouses, landed extra costs (freight/customs allocation), and returns to suppliers.

### Workflow Sequence
1. **Supplier Purchase (`purchase_export` / `purchase_import`):** Capture supplier invoice, warehouse destination, currency, line items, and purchase dates (`30`-day query window limit applies on export!).
2. **Warehouse Receipt (`receipts_to_warehouse_export` / `receipts_to_warehouse_import`):** Post physical intake quantities, batch/expiry dates, and serial numbers into warehouse inventory.
3. **Extra Cost Allocation (`extra_cost_export` / `extra_cost_import`):** Prorate transport, customs, or handling charges across stock items (`extra_cost_items[]`).
4. **Return to Suppliers (`return_to_suppliers_export` / `return_to_suppliers_import`):** Reverse damaged or unaccepted supplier stock.

---

## 3. Inventory & Warehouse Stock Movements

### Business Purpose
Track physical inventory across warehouses, internal transfers, inter-branch/cross-organizational transfers, periodic cycle counts (stocktaking), shrinkage/damage write-offs, serialized marking disaggregation, and multi-batch balance valuation.

### Core Operations & Transitions
| Workflow | Operations (Read / Write / Destructive) | Key Operational Notes |
| --- | --- | --- |
| Stock Balance Valuation | `balance`, `inventory_balance_export_by_currency`, `v2_inventory_balance_export` | Distinguish physical on-hand vs booked/reserved stock; watch `begin_date`/`end_date` format notes (`dd.mm.yyyy` vs `hh24:mi:ss`) |
| Internal Warehouse Transfer | `internal_movement_export` / `internal_movement_import` | Moves goods between warehouses inside the same `filial` |
| Cross-Organizational Movement | `cross_organizational_movement_export` / `import` / `status_change` | Requires status transitions between source and receiving `filial` |
| Stocktaking & Write-Offs | `stocktaking_export`/`import`, `write_off_export`/`import` | Reconciles physical count variance or posts spoiled/lost stock |
| Marking Disaggregation | `marking_disaggregation` | Splits aggregated box/pallet `DataMatrix` codes into unit markings |
| Equipment Tracking | `equipment_balance_export`, `equipment_movement_*`, `equipment_request_*` | Tracks trade equipment (coolers, racks) at outlets (`status_change` + destructive deletes guarded) |
| Warehouses Reference | `warehouse_export` / `warehouse_import` | Warehouse codes, names, and branch bindings |

---

## 4. Returns & Rejection Reasons

### Business Purpose
Record full or partial post-delivery returns from retail outlets linked to documented return reasons (`return_reason_export`) so stock and customer debt settle accurately.

- **Key operations:** `return_export`, `return_import`, `return_reason_export`, `return_reason_import`.
- **Note:** Role-level `403 Forbidden` is possible on `return_reason_export` when the API user lacks return-reason lookup rights (`API-D07`).

---

## 5. Logistics & Delivery Execution

### Business Purpose
Group approved orders into delivery trips (`logistics` / `logistics_import`), assign drivers/expeditors (`robot` / trip manifest), and bind mobile fiscal cash registers (`logistics_attach_cash_register` / `logistics_detach_cash_register`).

- **Transaction integrity:** `logistics_attach_cash_register` and `logistics_detach_cash_register` execute **all-or-nothing** rollbacks (unlike row-by-row document imports).

---

## 6. Field Merchandising & Visit Audits

### Business Purpose
Verify retail execution during rep and merchandiser visits using GPS coordinates, photo capture, and retail KPI rules documented on `smartup24.com/en/platform/sfa/`:
- **MML (Minimum Must List):** Required core assortment present at outlet.
- **OSA / OOS (On-Shelf Availability / Out-of-Stock):** Track shelf presence vs stockouts.
- **Perfect Store, Planograms, Price Tags & Shelf Share:** Exposed as **read-only** API endpoints:
  - `displays_export`
  - `planned_visits_export`
  - `planograms_export`
  - `price_tags_export`
  - `shelf_shares_export`
- **Capability Note:** Merchandising endpoints are read-only exports (`5/5` reads); direct write APIs for planogram configuration are not publicly documented.
