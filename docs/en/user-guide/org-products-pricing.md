# Organizations, Master Data, Pricing & Access Control

> Source basis: [api.greenwhite.uz](https://api.greenwhite.uz/) (`21.09.2026`), [smartup24.com/en/solutions/it-director/](https://www.smartup24.com/en/solutions/it-director/), and `catalog/catalog.json` (`97` official operations).

## 1. Organizations (`filial`), Projects (`subfilial`), Workspaces (`room`) & Warehouses

### Business Purpose
Model corporate legal/branch boundaries, sales territories, and physical inventory locations cleanly so financial ledgers, warehouse balances, and external API exports isolate tenant data accurately.

### Structural Hierarchy
```text
Company / Tenant (project_code: e.g. trade, anor, core)
 └─ Organization / Branch (filial: filial_id / filial_code)
     ├─ Subfilial / Business Project (subfilial_code)
     ├─ Workspace / Territory (room: room_id / room_code / room_type_code)
     │   └─ Assigned Agents / Robots (robot: robot_id / manager_code / person_id)
     └─ Warehouses (warehouse: warehouse_id / warehouse_code)
```

### Prerequisites & Permissions
- Tenant admin configures head vs branch `filial` records and assigns users/roles per branch.
- External integrations must confirm whether an API user belongs to a **single branch** or a **head-organization session** capable of spanning multiple `filial_id` records (see `v2_order_list` incident notes in [org-isolation-and-suspension.md](../org-isolation-and-suspension.md)).

### Expected Behavior & Related API Operations
- **Company-global references (`COMPANY_GLOBAL_REFERENCE`):** Entities like `inventory` (`/b/anor/mxsx/mr/inventory$export`), `product_group`, `producer`, `price_type`, and `v2_legal_person_list` exist at tenant/company scope rather than inside a single warehouse.
- **Branch/workspace operations:** `warehouse_export` (`/b/anor/mxsx/mkw/warehouse$export`), `room` (`/b/anor/mxsx/mrf/room$export`), `robot_export` (`/b/anor/mxsx/mrf/robot$export`).

### Common Troubleshooting
| Symptom | Likely Cause | Resolution |
| --- | --- | --- |
| Order/stock query returns wrong branch rows | Head-org API credential lacks branch isolation or endpoint streams company-wide (`v2_order_list`) | Verify branch assignment in user profile; treat `filial_id` header alone as insufficient without payload check |
| `401` on `/b/anor/...` reference call | `project_code` header set from URL path (`anor`) instead of tenant module (`trade`) | Prefer `project_code=trade` for Trade accounts (`API-D01`) |

---

## 2. Products, Units of Measure (UOM) & Categories

### Business Purpose
Standardize SKU definitions, serialized/batch tracking attributes, barcode lookups, weights/volumes, and reporting hierarchies across SFA ordering and DMS warehouse accounting.

### Core Concepts
- **Inventory Kinds (`inventory_kind`):** Enumerated across official contracts:
  - `P` — Finished products (`Products`)
  - `G` — Trade goods (`Goods`)
  - `M` — Raw materials (`Materials`)
- **Units of Measure (`UOM`):** SmartUp embeds UOM fields (`measure_id`, `measure_name`, `unit_of_measure_name`, `box_quant`, `product_unit_id`) directly inside inventory and transaction line items rather than exposing a standalone UOM reference endpoint (known capability gap).
- **Product Groups & Types (`product_group`):** Two-level classification tree pairing `product_group` (`product_group_id`, `code`, `name`, `product_kind`, `state`) with child `product_group_types[]` (`product_type_id`, `code`, `name`, `order_no`). A single SKU attaches via `groups[]` (`group_id`, `group_code`, `type_id`, `type_code`).
- **Producers & Services:** Managed independently via `producer` / `producers_import` and `service_export` / `service_import`.

### Related API Operations
| Domain | Read Operations | Write Operations (Disabled in Alpha) |
| --- | --- | --- |
| Products / SKUs | `inventory`, `v2_inventory_list` (`$list` cursor) | `inventory_import`, `product_photo_import` |
| Groups & Producers | `product_group`, `v2_product_group_list`, `v2_product_type_list`, `producer`, `service_export` | `product_group_import`, `producers_import`, `service_import` |

### Common Troubleshooting
- **Missing standalone UOM endpoint:** Extract UOM metadata from `inventory` or order line snapshots.
- **External access override (`API-D07`):** Notice `inventory` explicitly blocks fixed login lists unless external API permissions are properly granted on the service role.

---

## 3. Pricing & Promotional Discounts

### Business Purpose
Separate customer/channel price lists (`price_type`), effective SKU prices (`product_price`), and promotional margin/gift rules (`action_margins`) so reps and integrations apply consistent commercial terms.

### Prerequisites & Permissions
- Price lists (`price_type_code` / `price_type_id`) must exist in active state (`state=A`) before assigning SKU unit prices.
- Currency precision rules apply strictly: monetary values must be processed via fixed-point `Decimal`, never binary floats (`API-D11`).

### Expected Behavior & Quirk Notes
- **`price_type` (`/b/anor/api/v2/mkr/price_type$export`):** Requires `limit` (`max 100`) and `offset`; returns `{count, data}` where `count` may arrive as a **numeric string** (`"5"`).
- **`product_price` (`/b/anor/api/v2/mkf/product_price$export`):** Despite its `/api/v2/` route, returns `{inventory[]}` (not `{data[]}`) and enforces `project_code=trade` on Trade tenants (`API-D01`, `API-D03`).
- **Promotions (`v2_action_export` / `/b/anor/api/v2/mcg/action:export`):** Exposes active campaign definitions, condition rules, bonus thresholds, and product scopes; standalone discount CRUD outside `action:export` is undocumented.

### Related API Operations
- Reads: `price_type`, `product_price`, `v2_action_export`
- Writes (disabled): `price_type_import`, `inventory_price_import`

---

## 4. Legal & Natural Persons (Customers) & Contracts

### Business Purpose
Maintain B2B legal entities (with INN/TIN, MFO, multi-bank accounts, and delivery coordinates) and B2C/sole-proprietor natural persons alongside formal sales/credit contracts.

### Key Master-Data Entities
- **Legal Persons (`legal_person`, `v2_legal_person_list`):** Includes `person_id`, `code`, `name`, `short_name`, `tin` / tax identifiers, `bank_accounts[]` (`is_main`, `currency_code`, `mfo`, `bank_name`), `delivery_addresses[]` (`latlng`, `default_delivery_address`), `groups[]`, and assigned `rooms[]`.
- **Natural Persons (`natural_person`, `v2_natural_person_list`):** Captures personal identifiers, `delivery_addresses[]`, `groups[]`, and room assignments.
- **Person Groups (`persons_group_export` / `v2_person_group_list` / `v2_person_type_list`):** Hierarchical customer segmentation (`channel`, `category`, `segment`).
- **Contracts (`contract` / `contract_import`):** Binds customer credit ceilings, validity dates (`contract_date`, `expiry_date`), currency/amount limits, and nested `sub_contracts[]` (`sub_contract_id`, `sub_contract_date`, `sub_contract_number`, `amount`, `expiry_date`).

### Common Troubleshooting
- **Missing customer on order import:** Verify `client_code` / `person_code`, active `state`, and `room` assignment before creating deals.
- **Leading zeros stripped by Excel/JSON converters:** Never cast `code`, `tin`, `mfo`, `subfilial_code`, or numeric IDs like `"001"` to integer (`F24`).

---

## 5. Employee Roles, `robot` Assignments & Security Controls

### Business Purpose
Control territory visibility, document approvals, warehouse access, and external API authentication without leaking sensitive commercial records.

### Publicly Documented Governance Model ([smartup24.com/en/solutions/it-director/](https://www.smartup24.com/en/solutions/it-director/))
- **Authentication & Access:** Role-based access control (RBAC) across branches, departments, warehouses, and territories; supports SSO, two-factor authentication (2FA), device/session monitoring, and trusted IP restrictions.
- **API & Role Exemptions (`API-D07`):**
  - `13` catalog endpoints bypass the external-access company flag, while `inventory` and `product_price` block fixed login lists unless explicitly permitted.
  - Role-level `403 Forbidden` responses occur per-user even on otherwise accessible tenants (observed in live read audits on `v2_order_v3_export` and `return_reason_export`).
- **Staff Directory Gap:** SmartUp does **not** expose `/b/anor/mxsx/mr/staff$export` (confirmed unsupported candidate `#98`). Agent-to-territory and manager links live on **`robot_export`** (`robot[]`, `robot_name`, `user_code`, `manager_code`, `rooms[]`, `roles[]`).
