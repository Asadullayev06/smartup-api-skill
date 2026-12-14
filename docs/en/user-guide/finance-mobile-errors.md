# Finance, Mobile Offline Sync, Reporting & Error Playbook

> Source basis: [smartup24.com/en/platform/integrations/](https://www.smartup24.com/en/platform/integrations/), [smartup24.com/en/support/](https://www.smartup24.com/en/support/), [api.greenwhite.uz](https://api.greenwhite.uz/) (`21.09.2026`), and `catalog/findings.json`.

## 1. Financial Transactions & Customer Debt (`SmartUp FIN`)

### Business Purpose
Manage receivables, customer cash/bank settlements, payment offsetting against open orders/consignments, and verifiable customer debt statements.

### Core Entities & API Operations
| Workflow | Documented Operations | Operational Notes |
| --- | --- | --- |
| Customer Payments (`cashin`) | `cashin` (read), `payments_from_clients_import`, `payments_from_clients_offsetting_cancel` (destructive) | Uses `dd.mm.yyyy` dates (`API-D02` observed date sensitivities); `offsetting_cancel` rolls back **all-or-nothing** |
| Cashbook Operations | `cash_operations_export` / `cash_operations_import` | Branch cashbox inflows/outflows |
| Bank Statements | `bank_statements_export` / `bank_statements_import` | Bank settlement reconciliation |
| Debt Reconciliation Acts | `v2_reconciliation_act_export` (`/b/trade/api/v2/tfin/reconciliation_acts:export`) | **Quirk (`API-D05`):** Request uses ISO timestamps `yyyy-MM-ddTHH:mm:ss` rather than `dd.mm.yyyy`; verify customer debt totals with `Decimal` precision |
| Opening Balances & Payroll | `init_manufacture_balance_import`, `payroll_book_import` | Write-only initialization endpoints (disabled in alpha) |

### Common Troubleshooting
- **Customer balance mismatch vs ERP:** Reconcile both closed orders, unapplied `cashin` advances, cancelled offsets (`payments_from_clients_offsetting_cancel`), and consignment schedules (`order_consignments[]`).
- **Monetary rounding discrepancy:** Never parse financial amounts through float64 JSON numbers in JS/Python; preserve string/Decimal forms (`Decimal("12500.33")`).

---

## 2. Mobile Application & Offline Sync Workflows

### Business Purpose
Allow field reps, merchandisers, and drivers to capture orders, photos, visit KPIs, and payments even in zero-connectivity outlets and synchronize reliably when connectivity resumes ([smartup24.com/en/platform/sfa/](https://www.smartup24.com/en/platform/sfa/)).

### Documented Operational Behavior
- **Offline capture & local queue:** Mobile SFA queues draft orders, visit check-ins, photo audits, and receipts locally and syncs upon network recovery.
- **Data validation & replay loop ([smartup24.com/en/platform/integrations/](https://www.smartup24.com/en/platform/integrations/)):** When mobile or external sync transactions fail validation, SmartUp operational teams recommend the **`REJECT -> OWNER -> FIX -> REPLAY`** discipline: reject invalid payloads visibly (never fail silently), assign an operational owner, correct master data or period locks, and replay cleanly via idempotent keys (`external_id`).

---

## 3. Reporting, BI & Official AI MCP Guidance

### Choosing the Right Read Mechanism
- **Low-latency operational lookups & paginated incremental sync (`API v2 $list`):** `v2_order_list`, `v2_order_products_list`, `v2_inventory_list`, `v2_legal_person_list`, `v2_natural_person_list`, `v2_product_group_list`, `v2_product_type_list`, `v2_person_group_list`, `v2_person_type_list` — poll using HTTP headers `cursor` and `limit` (`<= 1000`), stopping when `meta.next_cursor == "-1"`.
- **Deep order export (`API v3`):** `v3/tdeal/order$export` uses `page_number` in JSON body (`100` orders/page).
- **Natural-language BI analytics:** For interactive BI reporting against authorized company data without writing bespoke ETL pipelines, evaluate Green White's hosted official MCP server (`https://mcp.greenwhite.uz/`, `OAuth 2.1 + PKCE`, Streamable HTTP); see [mcp-connector-analysis.md](../mcp-connector-analysis.md). Remember **Easy Reports** and custom BI report templates inside the UI have **no public REST export API**.

---

## 4. Common Application & Integration Errors Playbook

| Error Symptom / Code | Verified / Documented Cause | Safe Remediation |
| --- | --- | --- |
| HTTP `401 Unauthorized` | Wrong credentials OR wrong `project_code` header (e.g., `anor` instead of `trade` on Trade tenant — `API-D01`) OR disabled API access flag | Confirm `project_code` against tenant module (`trade`), verify Basic Auth username/password without stripping trailing whitespace (`F35`), stop on `401` (`F18`) |
| HTTP `403 Forbidden` | Account/role lacks external API access or specific module permission (e.g., `inventory` fixed login block `API-D07`, `v2_order_v3_export`, `return_reason_export`) | Do not retry in loops; ask tenant admin to grant role & external-access permission (`API-D07`) |
| HTTP `429 Too Many Requests` or `limits.left_limit_quant == "0"` | Daily per-URI quota exhausted (`limits.has_limit == "Y"`) | Inspect `limits.left_limit_quant` after every response; halt batch cleanly rather than inventing fallback retry quota values (`F35`) |
| HTTP `200 OK` with application error JSON | SmartUp returns validation/business errors inside JSON (`error_code`, `message`, `errors[]`) alongside HTTP `200` | Always inspect response body keys before marking a request successful (`F11`/`F13`) |
| HTTP `500` / Gateway Timeout (`visit$export`, `cashin`) | Unbounded or heavy query timing out server-side | Narrow range to explicit `1`-day window and single `filial_id`; do not auto-retry |
| Duplicate import silently missing from `successes[]` and `errors[]` | Company duplicate policy set to `Skip` without matching `external_id` | Always attach deterministic `external_id` and reconcile read-back after import |
| Old URL `api.smartup.online` fails DNS | Retired legacy hostname (`NXDOMAIN`); `smartup.online` retires `2026-12-19` | Migrate base URL to canonical `https://app-api.smartup.online` ([migration-2026.md](../migration-2026.md)) |

### Escalation Checklist ([smartup24.com/en/support/](https://www.smartup24.com/en/support/))
When reporting persistent application or API issues to vendor/IT support (never attach raw credentials or PII to public issues):
1. Timestamp with explicit timezone (`UTC+5` / `Asia/Tashkent`).
2. User role and organization scope (`filial_code` / single-branch vs head-org — **anonymized** in public repos).
3. Exact endpoint route, `project_code` header, and sanitized request date filters/pagination parameters.
4. Sanitized HTTP status, correlation/trace ID if present, and categorized `error_code`.
