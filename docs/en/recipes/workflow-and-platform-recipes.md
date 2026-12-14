# Workflow, Platform & Recovery Recipes (Recipes 8–14)

> **Status: Documented Design.** Write execution and live SmartUp requests remain **disabled** in this alpha release.

---

## Recipe 8: Order Preparation (`Write Execution Disabled`)

- **Operation IDs:** `order_import`, `order_change_status`, `order_attach_data`, `order_attach_marking_codes`
- **Data Dependencies:** Verified active `filial_code`, `room_code`, `robot_code`, `client_code`, `warehouse_code`, `price_type_code`, SKU `product_code`/`product_unit_id`, and `external_id`.
- **Required Permissions:** Deal import/mutation role + explicit trusted `WriteApprovalToken` (`assert_operation_allowed` requires all `10` independent F34 controls in future operational builds).
- **Contracts & Headers:** `POST /b/trade/txs/tdeal/order$import` -> `{order: [{..., order_products: [...], order_gifts: [...], order_actions: [...], order_consignments: [...]}]}`; Response `{successes[], errors[], limits}`.
- **Pagination & Sync:** Single-batch small-document submission only; attach unique deterministic `external_id` per order AND per line item before dispatch.
- **Storage Design:** Outbox queue `(outbox_id UUID, filial_id, external_id UNIQUE, payload_hash, state CHECK (state IN ('draft','validated','approved','dispatched','confirmed','rejected')))`.
- **External Identifiers & Dedup:** If company duplicate rule is `Skip`, skipped rows vanish from BOTH `successes[]` and `errors[]` (`API-D09`); always read back via `order_export(external_id=...)`.
- **Error Handling:** `order_import` commits row-by-row; `order_attach_marking_codes` rolls back all-or-nothing. Keep `WRITE_EXECUTION_ENABLED = False` locally.
- **Verification Limitations:** Write operations have zero live sandbox runs (`sandbox_verified: false`, `enabled: false`); `order_gifts`/`order_actions` inherit `order_products[]` schema notes.
- **Automated Testing:** Run `validate_request_contract` + `prepare_write_approval` against synthetic orders (`codegen.py` write safety tests).

---

## Recipe 9: Multi-Branch Reporting

- **Operation IDs:** `v2_order_list`, `warehouse_export`, `room`, `robot_export`, `contract`, `order_export`
- **Data Dependencies:** Maintain an authoritative branch registry mapping authorized `filial_id` and `filial_code` values (`subfilial_code` optional).
- **Required Permissions:** Multi-branch BI service account explicitly audited by IT admin (NEVER assume a single-branch key is isolated without server confirmation `F15`).
- **Contracts & Headers:** Compare endpoints returning company-wide streams (`v2_order_list`) against `filial_codes[]` batch filters (`order_export`, `contract`, `visit_export`).
- **Pagination & Sync:** Iterate per-filial cursors or filter `filial_codes[]` explicitly in small batches while validating `limits.left_limit_quant`.
- **Storage Design:** Tenant/branch partitioning on **every** analytical fact table: composite PK/partition key `(filial_id, entity_id)`.
- **External Identifiers & Dedup:** Prefix/namespace surrogate warehouse keys by `filial_id` because local codes (`"001"`) can repeat across branches.
- **Error Handling:** Quarantine entire page if any row's `filial_id` sits outside the authorized allowlist (`F21` fail-closed rule).
- **Verification Limitations:** `v2_order_list` org-scope behavior triggered active incident `ORG-INC-FD98750B16B3`.
- **Automated Testing:** Assert row-partitioning and unexpected-`filial_id` rejection in **App C (`postgres_sync`)** isolation tests.

---

## Recipe 10: Excel Export Pipeline

- **Operation IDs:** `inventory`, `product_price`, `order_export`, `balance`
- **Data Dependencies:** Normalized `Decimal` tables extracted from API sync or staging SQLite/PostgreSQL stores.
- **Required Permissions:** Read-only exports for scheduled analysts (`enabled` requires prior verification).
- **Contracts & Headers:** Flatten `inventory[]`, `order[]`, `order_products[]` hierarchies cleanly into relational sheets (`Products`, `Prices`, `Orders`, `OrderLines`, `RunMetadata`).
- **Pagination & Sync:** Generate workbooks strictly from verified local staging tables (never stream unpaginated multi-month SmartUp HTTP calls synchronously on UI button clicks).
- **Storage Design:** Export columns formatted explicitly as **Text** for `code`, `tin`, `mfo`, `barcode`, `phone`, and `product_id` so Excel never strips leading zeros (`"00123"` -> `"00123"`, NOT `123`)! Monetary cells use `2`/`4` decimal places (`Decimal`).
- **External Identifiers & Dedup:** Include `filial_code`, `deal_id`, and `external_id` columns on transactional sheets for audit traceability.
- **Error Handling:** Include an `ExtractionWarnings` tab noting any incomplete quota runs, date windows, or unverified contract fields.
- **Verification Limitations:** Design-only workbook layout helper (`openpyxl`/`csv` UTF-8 BOM output).
- **Automated Testing:** CSV/sheet serializer test checking leading-zero ID preservation (`"001"`) and `Decimal("12500.33")` precision.

---

## Recipe 11: PostgreSQL Integration

- **Operation IDs:** `v2_inventory_list`, `v2_legal_person_list`, `v2_order_list`, `balance`
- **Data Dependencies:** DDL tables for `sync_checkpoints`, `raw_staging`, `dim_products`, `dim_customers`, `fact_orders`, and `reconciliation_runs`.
- **Required Permissions:** Read credentials bound to approved `filial_id` + PostgreSQL role scoped to ETL schema (`INSERT`/`UPDATE`/`SELECT` on sync tables).
- **Contracts & Headers:** Cursor headers on `$list` (`cursor`, `limit`) and body date bounds on `balance`.
- **Pagination & Sync:** Transactional micro-batches: fetch 1 page -> validate contract -> stage raw JSON -> `INSERT ... ON CONFLICT DO UPDATE` -> update `sync_checkpoints` inside **one PostgreSQL DB transaction**.
- **Storage Design:** Explicit `TEXT` for IDs (`product_id`, `deal_id`, `filial_id`, `code`), `NUMERIC(18,4)` for money/quantities, `TIMESTAMPTZ` converted safely from `SMARTUP_TIMEZONE` (`Asia/Tashkent`, `UTC+5`).
- **External Identifiers & Dedup:** Store both SmartUp surrogate ID (`deal_id`) and caller `external_id` (`UNIQUE` partial index where not null).
- **Error Handling:** Roll back current page transaction on schema or DB constraint failure; keep previous checkpoint intact.
- **Verification Limitations:** Tested end-to-end against synthetic mock responses + SQLite-compatible DDL execution inside **Reference App C (`smartup.apps.postgres_sync`)**.
- **Automated Testing:** Run multi-page cursor sync, idempotent re-run dedup check, crash recovery before checkpoint commit, and reconciliation check (`test_reference_apps.py`).

---

## Recipe 12: ERP and CRM Integration

- **Operation IDs:** `order_export`, `order_import`, `legal_person`, `legal_person_import`, `contract`, `cashin`, `warehouse_export`
- **Data Dependencies:** Bidirectionally map ERP master-data GUIDs/codes (`external_id`) against SmartUp `code` / `person_id` / `product_id` / `warehouse_code`.
- **Required Permissions:** Separate read-only integration service account for inbound BI/ERP ingestion vs tightly-scoped approval-gated write pipeline (`F34`).
- **Contracts & Headers:** `external_id` acts as the canonical cross-system correlation key across customers, contracts, orders, returns, and payments.
- **Pagination & Sync:** Eventual consistency via short polling intervals (`v2_*_list` cursor) + outbox worker for writes once operationally approved.
- **Storage Design:** Dedicated mapping table `erp_smartup_id_map(entity_type, erp_id, filial_id, smartup_id, external_id, sync_state)`.
- **External Identifiers & Dedup:** Generate deterministic idempotency keys (`ERP-{doc_type}-{erp_doc_id}`) BEFORE queuing any outbound import; never rely on positional array indices.
- **Error Handling:** Implement vendor-recommended **`REJECT -> OWNER -> FIX -> REPLAY`** dead-letter queue for business rejections (`errors[]`).
- **Verification Limitations:** Outbound writes blocked (`ALPHA_RUNTIME_ACTIVATION_ENABLED = False`).
- **Automated Testing:** End-to-end mock contract test covering mapping lookup, validation failure routing, and outbox idempotency.

---

## Recipe 13: API Host Migration (`2026-12-19` Cutover)

- **Operation IDs:** All `97` documented operations moving to `https://app-api.smartup.online`
- **Data Dependencies:** Complete inventory of hardcoded URLs, webhooks, TLS trust stores, and firewall egress rules referencing `api.smartup.online` (already `NXDOMAIN` on `2026-12-14`) or `smartup.online` (cutoff **`2026-12-19`**).
- **Required Permissions:** Network allowlist updates (`app-api.smartup.online:443`) + separate `MigrationDiagnosticPolicy` (`F02`) if pre-cutoff read-only comparisons are performed manually.
- **Contracts & Headers:** Verify `project_code` and Basic Auth headers against `app-api.smartup.online` explicitly; never allow credential-bearing HTTP redirects (`follow_redirects=False`).
- **Pagination & Sync:** Replay synthetic/captured responses through `compare_captures_semantic` (`src/smartup/migration.py` & `scripts/compare_shapes.py`) separating semantic values from wire shape drift (`100` vs `"100.00"`).
- **Storage Design:** Log `api_origin` alongside verification records (`F33`) so old-host observations never masquerade as new-host validations.
- **External Identifiers & Dedup:** Verify zero drift in leading-zero codes and `Decimal` numeric strings during shadow read comparisons.
- **Error Handling:** Legacy diagnostic policy automatically refuses writes (`READ` only) and refuses authenticated runs past `2026-12-19` or with redirects.
- **Verification Limitations:** Live authenticated legacy-host probes remain disabled during this session.
- **Automated Testing:** Run `tests/unit/test_migration_and_evidence.py` + `scripts/compare_shapes.py` against `examples/synthetic/{old,new}_order_export.json`.

---

## Recipe 14: Error Recovery & Reconciliation

- **Operation IDs:** `order_export`, `return_export`, `v2_reconciliation_act_export`, `balance`, `v2_order_v3_export`
- **Data Dependencies:** Source-of-truth SmartUp counts/totals + downstream SQL staging counts/checksums across matching `(filial_id, date_window)`.
- **Required Permissions:** Read-only reconciliation role with access to order, return, payment, and stock endpoints.
- **Contracts & Headers:** Watch mixed date conventions (`dd.mm.yyyy`, `dd.mm.yyyy hh24:mi:ss`, `DD/MM/YYYY` on `visit_aggregated_export`, ISO `T` on `v2_reconciliation_act_export`) and HTTP `200` error envelopes.
- **Pagination & Sync:** Nightly sliding reconciliation window (`yesterday - 7d` to `today`) catches late status mutations, backdated returns, and `Skip`-mode import omissions.
- **Storage Design:** Audit table `reconciliation_runs(run_id, stream, window_start, window_end, source_count, target_count, total_amount_diff NUMERIC, status)`.
- **External Identifiers & Dedup:** Compare set difference on `(filial_id, deal_id / external_id)` plus `SUM(total_amount)` using `Decimal` arithmetic.
- **Error Handling:** Classify HTTP `401`/`403`/`429`, HTTP `200` errors, quota exhaustion, and mismatched `filial_id` cleanly using sanitized error codes (no raw credentials/PII in alerts). Follow `REJECT -> OWNER -> FIX -> REPLAY`.
- **Verification Limitations:** Designed and tested with synthetic ledger discrepancies (`Reference App C` reconciliation step).
- **Automated Testing:** Assert reconciliation flags count mismatch & decimal sum delta in `tests/unit/test_reference_apps.py`.
