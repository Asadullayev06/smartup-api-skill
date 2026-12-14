# Core Synchronization & Reporting Recipes (Recipes 1–7)

> Every design below uses `POST https://app-api.smartup.online`, `project_code` aligned with tenant licensing (`trade`), TLS certificate verification, redirect rejection (`follow_redirects=False`), `Decimal` numeric parsing, string ID preservation, and HTTP `200` error-body inspection. **Status: Documented Design (live runs suspended).**

---

## Recipe 1: Full Product Synchronization

- **Operation IDs:** `inventory`, `product_group`, `producer`, `service_export`
- **Data Dependencies:** Sync `product_group` and `producer` first so category (`groups[].group_code`, `type_code`) and brand foreign keys resolve before `inventory`.
- **Required Permissions:** External API access flag + inventory export permission (`API-D07` notes fixed login lists are blocked by `inventory`).
- **Contracts & Headers:** Request `{code?, begin_created_on?, end_created_on?, begin_modified_on?, end_modified_on?}` (`dd.mm.yyyy` dates); Response `{inventory[], limits}`. Embeds UOM attributes (`measure_id`, `measure_name`, `box_quant`).
- **Pagination & Sync:** No cursor/page pagination on classic `inventory` (`mode: none`); partition initial loads by created-date slices if catalog is large.
- **Storage Design:** Composite unique key `(tenant_project, code)` / `(tenant_project, product_id)` preserving string leading zeros (`"00042"`).
- **External Identifiers & Dedup:** Upsert on `product_id` (internal) paired with `code` / `barcode`; preserve `external_id` where populated.
- **Error Handling:** Stop on `401`/`403`; pause on `limits.left_limit_quant <= 0` (remember numeric-string serialization `API-D11`).
- **Verification Limitations:** `inventory` returned historical permission-blocked/empty check without live sampled rows; `product_group` is `COMPANY_GLOBAL_REFERENCE`.
- **Automated Testing:** Validate response payload with `validate_response_contract` using synthetic `inventory[]` fixture via `httpx.MockTransport`.

---

## Recipe 2: Incremental Product Synchronization

- **Operation IDs:** `v2_inventory_list`, `v2_product_group_list`, `v2_product_type_list`
- **Data Dependencies:** Initial seed or cursor `0`; load `v2_product_group_list` and `v2_product_type_list` cleanly alongside `v2_inventory_list`.
- **Required Permissions:** External API access + `/api/v2/mr/*$list` read permission.
- **Contracts & Headers:** Request headers `{filial_id, project_code, cursor, limit}` (`limit <= 1000`); Response `{data[], meta: {next_cursor}}` (no `limits` object). Numeric IDs (`product_id`, `modified_id`) arrive as JSON strings (`API-D11`).
- **Pagination & Sync:** Loop `POST` updating header `cursor = meta.next_cursor` until `meta.next_cursor == "-1"`; persist final cursor transactionally after DB commit.
- **Storage Design:** Reference `sync_checkpoints(stream_name PRIMARY KEY, next_cursor TEXT, updated_at TIMESTAMPTZ)` + `dim_products` partitioned by `(tenant_project, product_id)`.
- **External Identifiers & Dedup:** `v2_inventory_list` sorts ascending by `modified_id`; deduplicate idempotently via `ON CONFLICT (product_id) DO UPDATE`.
- **Error Handling:** Do NOT advance checkpoint until page batch commits; alert if HTTP `200` includes `error_code` or malformed `meta`.
- **Verification Limitations:** Historical `v2_inventory_list` probe returned `authenticated` with empty window (`inconclusive`).
- **Automated Testing:** Multi-page `MockTransport` test returning `next_cursor="101"` then `"-1"` (verified in App C & `test_codegen.py`).

---

## Recipe 3: Price Monitoring

- **Operation IDs:** `price_type`, `product_price`, `v2_action_export`
- **Data Dependencies:** Requires SKU IDs/codes from `v2_inventory_list` / `inventory` and price list definitions from `price_type`.
- **Required Permissions:** External access + pricing (`mkr`/`mkf`) permissions (`product_price` enforces explicit `project_code=trade` and blocks fixed login lists).
- **Contracts & Headers:**
  - `price_type`: `{limit, offset}` (`limit <= 100`) -> `{count, data[]}` (`count` may be numeric string `"5"`).
  - `product_price`: `{price_type_code?, ...}` -> `{inventory[], limits}` (**Note `API-D03`:** returns `{inventory[]}`, NOT `{data[]}`).
  - `v2_action_export`: promo rules & condition/bonus tables.
- **Pagination & Sync:** `price_type` uses `offset-limit`; `v2_action_export` uses `offset-limit`. Snapshot at scheduled intervals into `price_history`.
- **Storage Design:** Store `price_amount NUMERIC(18,4)` via `Decimal` (never float64), indexed by `(filial_id, price_type_code, product_code, observed_at)`.
- **External Identifiers & Dedup:** Compare latest snapshot hash per `(price_type_code, product_code)` to record only genuine delta events.
- **Error Handling:** `v2_action_export` returned `401` on `project_code=anor` in historical run — always use `project_code=trade` (`F19`/`API-D01`).
- **Verification Limitations:** `price_type` and `product_price` had `8` historical sampled response checks (`header_only_unverified` org scope); `v2_action_export` pending post-suspension verification.
- **Automated Testing:** Implemented and tested offline in **Reference App B (`smartup.apps.price_monitor`)**.

---

## Recipe 4: Stock Balance Synchronization

- **Operation IDs:** `balance`, `inventory_balance_export_by_currency`, `v2_inventory_balance_export`, `warehouse_export`
- **Data Dependencies:** Load `warehouse_export` and `v2_inventory_list` first to map `warehouse_code` and SKU attributes.
- **Required Permissions:** Warehouse & inventory balance read permissions per `filial_id`.
- **Contracts & Headers:**
  - `balance` & `inventory_balance_export_by_currency`: **Date Discrepancy:** Parameter table states `date(dd.mm.yyyy hh24:mi:ss)` while official example uses `dd.mm.yyyy`; pass explicit 1-day bounds.
  - `v2_inventory_balance_export`: `/b/trade/api/v2/mkw/inventory_balance:export` (`offset-limit`).
- **Pagination & Sync:** Poll scheduled point-in-time snapshots partitioned per `filial_id` and `warehouse_code`.
- **Storage Design:** Snapshot table `(filial_id, warehouse_code, product_code, batch_number, expiry_date, snapshot_ts, on_hand_qty NUMERIC, booked_qty NUMERIC)`.
- **External Identifiers & Dedup:** Key by `(filial_id, warehouse_code, product_code, card_code, expiry_date)`.
- **Error Handling:** Distinguish physical `on_hand` vs `booked`/`reserved` stock held by unshipped orders; guard quota headers (`limits`).
- **Verification Limitations:** `balance` and `v2_inventory_balance_export` observed empty test windows in Phase 0.2.1; `balance` date-format edge case remains open.
- **Automated Testing:** Mock snapshot fixture parsing `Decimal` balances and validating negative-stock alerts cleanly.

---

## Recipe 5: Sales Export Synchronization

- **Operation IDs:** `v2_order_list`, `v2_order_products_list`, `v2_order_v3_export`, `order_export`
- **Data Dependencies:** Master data (`legal_person`, `natural_person`, `room`, `robot_export`, `warehouse_export`) for foreign-key enrichment.
- **Required Permissions:** Deal export permissions (`v2_order_v3_export` may return role-level `403`). **CRITICAL:** `v2_order_list` streams across **all company filials** when called by multi-filial credentials!
- **Contracts & Headers:**
  - `order_export`: `{begin_modified_on, end_modified_on, filial_code?, ...}` -> `{order[], limits}` (silent **30-day window** without explicit filters!).
  - `v2_order_list`: header `cursor`/`limit` -> `{data[], meta.next_cursor}` + `order_products[]` / `v2_order_products_list`.
  - `v2_order_v3_export`: `{page_number, ...}` -> `100` deals/page + `{order[], metadata, limits}`.
- **Pagination & Sync:** Prefer `v2_order_list` (with strict `filial_id` row filtering) or chunked `order_export` (`<= 30`-day windows) + `v2_order_v3_export` (`page_number`).
- **Storage Design:** Header table `fact_orders(filial_id, deal_id PRIMARY KEY, external_id, deal_time, status, total_amount NUMERIC)` + child `fact_order_lines`.
- **External Identifiers & Dedup:** Deduplicate strictly by `(filial_id, deal_id)`; correlate outbound ERP orders via `external_id`.
- **Error Handling:** Quarantine/abort batch on unexpected `filial_id` rows (`F15`/`F21`); inspect HTTP `200` error envelopes; preserve remaining `order_gifts`/`order_actions` schema ambiguities.
- **Verification Limitations:** **`v2_order_list` is suspended under active org-scope incident `ORG-INC-FD98750B16B3`.** `v2_order_v3_export` returned role `403`.
- **Automated Testing:** Tested via `MockTransport` cursor + org-isolation filter in **Reference App C (`smartup.apps.postgres_sync`)**.

---

## Recipe 6: Customer Master-Data Synchronization

- **Operation IDs:** `v2_legal_person_list`, `v2_natural_person_list`, `legal_person`, `natural_person`, `persons_group_export`, `v2_person_group_list`, `v2_person_type_list`
- **Data Dependencies:** Sync `v2_person_group_list` and `v2_person_type_list` (watch `API-D10` filter quirk: omit `person_group_ids` filter or verify client-side!).
- **Required Permissions:** External access + customer directory read permissions (`COMPANY_GLOBAL_REFERENCE`).
- **Contracts & Headers:** `v2_*_list` uses `cursor`/`limit` headers (`meta.next_cursor == "-1"` end); `legal_person`/`natural_person` carry nested `bank_accounts[]`, `delivery_addresses[]`, `rooms[]`, `groups[]`.
- **Pagination & Sync:** Cursor-based incremental sync via `v2_legal_person_list` and `v2_natural_person_list`, enriched as needed by `legal_person` (`tin`, `mfo`).
- **Storage Design:** Store `code`, `tin`, `mfo`, `pinfl` strictly as `TEXT` (preserving leading zeros); normalize `delivery_addresses` & `bank_accounts` child tables.
- **External Identifiers & Dedup:** Key by `(person_kind, person_id)` with unique index on `(code)` where present.
- **Error Handling:** Client-side filter fallback for `v2_person_type_list` (`API-D10`).
- **Verification Limitations:** `v2_legal_person_list` and `v2_person_type_list` passed historical response checks; `legal_person` full array enrichment remains inconclusive.
- **Automated Testing:** Verify leading-zero `tin`/`mfo` retention and nested address extraction via synthetic `legal_person` contract fixtures.

---

## Recipe 7: Financial Reporting

- **Operation IDs:** `cashin`, `v2_reconciliation_act_export`, `cash_operations_export`, `bank_statements_export`
- **Data Dependencies:** Sync `legal_person`, `contract`, and closed sales `order_export` headers before computing customer net receivables.
- **Required Permissions:** `SmartUp FIN` export permissions scoped to authorized `filial_id`.
- **Contracts & Headers:**
  - `cashin`: `dd.mm.yyyy` dates (`API-D02` format sensitivity); observed HTTP `500` on unbounded test query.
  - `v2_reconciliation_act_export`: ISO `yyyy-MM-ddTHH:mm:ss` timestamps (`API-D05` quirk!).
- **Pagination & Sync:** Partition queries into narrow date windows (e.g., `1` to `7` days) per `filial_id` to avoid gateway timeouts.
- **Storage Design:** Immutable ledger table `(filial_id, doc_kind, doc_id, doc_date, client_code, amount_decimal NUMERIC(18,4), currency_code)`.
- **External Identifiers & Dedup:** Deduplicate by `(filial_id, doc_kind, doc_id)` + `external_id`.
- **Error Handling:** Never auto-retry HTTP `500` timeouts without narrowing the date filter; halt on `429`/quota exhaustion.
- **Verification Limitations:** `cashin` experienced HTTP `500` in historical probe; `v2_reconciliation_act_export` returned empty test window.
- **Automated Testing:** Fixed-point `Decimal` balance-summing suite validating debt net = `orders - cashin - returns` on synthetic ledger rows.
