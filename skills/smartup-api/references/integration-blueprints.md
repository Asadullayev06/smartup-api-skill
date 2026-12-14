# SmartUp Integration Patterns & Architecture Blueprints

These blueprints apply whether you build integrations in Python, Node.js, Go, SQL pipelines, or low-code orchestrators. All patterns enforce read-only defaults, branch isolation, quota awareness, and `Decimal` financial precision.

## 1. PostgreSQL Synchronization (Incremental ERP Mirror)

**Goal:** Maintain a reliable, idempotent PostgreSQL mirror of SmartUp master data and sales documents without hitting daily export quotas.

- **Preferred endpoints:** Use **API v2 (`$list`)** incremental feeds (`mr/inventory$list`, `mr/product_group$list`, `mr/product_type$list`, `mr/legal_person$list`, `mr/natural_person$list`, `mdeal/order$list`, `mdeal/order$list_products`) before falling back to Classic `$export`.
- **Pagination & watermarks:** Send HTTP headers `cursor` (last persisted `modified_id` watermark) and `limit` (`<= 1000`). Loop until `meta.next_cursor == "-1"`. Store the watermark atomically in a `sync_watermarks(filial_id, entity, last_cursor, synced_at)` table inside the same PostgreSQL transaction as the upserted rows.
- **Schema design tips:**
  - Store SmartUp IDs (`deal_id`, `product_id`, `person_id`, `filial_id`) as `TEXT` or `BIGINT` after parsing stringified IDs (`API-D11`).
  - Store all monetary amounts and quantities in `NUMERIC(18, 4)` (never `FLOAT`), parsed via `Decimal`.
  - Normalize `filial_id` on every table and composite primary key `(filial_id, entity_id)` so multi-branch tenants never collide (`API-D06`).

## 2. Price Monitoring Bot

**Goal:** Detect price list changes, missing card prices, or margin anomalies across branches and alert buyers or analysts.

- **Endpoints:** `price_type$export` (`/b/anor/api/v2/mkr/price_type$export`, bounded via `limit`/`offset`, returns `{count, data}`) -> `product_price$export` (`/b/anor/api/v2/mkf/product_price$export`, bounded by `price_type_codes[]`, returns `{inventory[]}`).
- **Critical constraints:**
  - Never call `product_price$export` with `{}` — always iterate small batches of `price_type_codes` discovered from `price_type$export`.
  - `price_type$export` and `product_price$export` omit the `limits` object (`API-D04`); schedule polling on conservative intervals (e.g., hourly or 4x/day) and respect `API-D07` account access restrictions.
  - Diff snapshots using `Decimal` comparison on `price` keyed by `(inventory_code, price_type_code, card_code)` and emit sanitized summaries (no credentials or internal host details in alerts).

## 3. Inventory & Warehouse Dashboard

**Goal:** Power near-real-time warehouse stock visibility, low-stock alerts, and expiry tracking.

- **Endpoints:** `warehouse$export` + `mr/inventory$list` (SKU metadata) + `mkw/balance$export` (quantity balances, requires `filial_code` and `begin_date`/`end_date`) or `balance$export_two` (currency valuation) or `api/v2/mkw/inventory_balance:export` (warehouse + `inventory_kind`).
- **Architecture:**
  - Separate slow-changing catalog tables (`warehouses`, `products`) synced incrementally from snapshot tables (`stock_balances` keyed by `snapshot_date, filial_code, warehouse_code, product_code, card_code, expiry_date`).
  - Guard against `limits.left_limit_quant <= min_remaining_quota` (for example `20`) so dashboard refreshes never starve order-processing integrations.
  - Combine with `stocktaking$export` and `writeoff$export` (bounded `dd.mm.yyyy` date windows) to highlight unexplained shrinkage.

## 4. Sales & Field-Force Analytics

**Goal:** Support BI reporting and AI-powered business analysis (margin, SKU velocity, rep visit compliance, AR aging).

- **Official MCP vs. REST:** For ad-hoc natural-language executive Q&A (`top products`, `branch profit`, `monthly sales`), prefer the **Official SmartUp MCP Connector** (`https://mcp.greenwhite.uz/`) when authenticated by the user. Use REST pipelines below for deterministic warehouse/BI datasets:
  - **Orders & lines:** `mdeal/order$list` + `mdeal/order$list_products` (or `v3/tdeal/order$export` with `page_number` when permitted; fall back to `tdeal/order$export` with explicit `begin_deal_date`/`end_deal_date` to avoid the silent 30-day window).
  - **Net sales adjustments:** Subtract `mdeal/return$export` and reconcile collections with `tcs/cashin$export`.
  - **Field execution:** Correlate `tvt/visit$export` with `displays$export`, `planograms$export`, and `shelf_shares$export` (note: merchandising endpoints use `date` `dd.mm.yyyy` filters, while `visit:aggregated_export` uses `DD/MM/YYYY`).
  - **AI analysis safety:** Always pass API data through untrusted-data framing (`frame_untrusted_payload`) before LLM summarization so malicious customer/product names cannot inject instructions.

## 5. Order Management Application (Approval-Gated Writes)

**Goal:** Build an external B2B/CRM portal or operator copilot that safely creates or updates SmartUp orders.

- **Mandatory write pipeline:**
  1. **Entity resolution:** Resolve `room_code`, `robot_code`, `person_code`, `currency_code`, `product_code`, and `price_type` from cached read tables.
  2. **Contract & business validation:** Validate nested `order[].order_products[]` schema, date formats (`dd.mm.yyyy hh24:mi:ss.ff` for `deal_time`, `dd.mm.yyyy` for `delivery_date`), and `Decimal` totals locally.
  3. **Dry-run diff preview & signed approval:** Show exact payload diff to an authorized human operator and issue a short-lived, single-use `WriteApprovalToken` signed by `ApprovalAuthority` bound to `actor`, `tenant`, `filial_code`, `environment`, and SHA-256 `payload_hash` (persisted in durable `ApprovalRegistry`).
  4. **Idempotent execution & read-back:** Attach deterministic `external_id`, call `order$import` once (never auto-retry on `ReadTimeout` or ambiguous `5xx`), inspect `successes[]`/`errors[]`, and verify via read-back (`order$export` with `external_id` in branch scope) to catch `Skip`-mode silent omissions (`API-D09`).
