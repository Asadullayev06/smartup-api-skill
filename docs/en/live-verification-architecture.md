# SmartUp Live Verification & Operational Clearance Architecture (Section 9)

> [!WARNING]
> **Active Incident Suspension (`ORG-INC-FD98750B16B3`):** Live SmartUp verification remains **suspended** following an organization-scope mismatch observation on `v2_order_list`. Do **not** execute authenticated SmartUp requests or clear the incident lock automatically until account isolation is verified by the tenant administrator.

## 1. Organization Scope Taxonomy & `v2_order_list` Multi-Filial Review

SmartUp API endpoints fall into three documented organizational isolation classes (implemented programmatically in `classify_org_scope_model` inside `src/smartup/read_verifier.py`):

| Isolation Model | Characteristics & Examples | Production Policy Requirement |
| --- | --- | --- |
| **`COMPANY_GLOBAL_REFERENCE`** | Tenant-wide shared master data (`inventory`, `v2_inventory_list`, `product_group`, `v2_product_group_list`, `v2_product_type_list`, `producer`, `price_type`, `legal_person`, `v2_legal_person_list`, `natural_person`, `v2_natural_person_list`, `persons_group_export`, `v2_person_group_list`, `v2_person_type_list`, `return_reason_export`, `service_export`) | Safe across branches inside one authorized tenant, provided external-access permissions apply |
| **`MULTI_FILIAL_COMPANY_STREAM`** | Official documentation states endpoint streams deals across **all company filials** and includes row-level `filial_id` (`v2_order_list`, `v2_order_products_list`) | **Mandatory row-level `filial_id` filtering** AND single-branch account verification before multi-tenant BI ingestion; head-org credentials will expose sibling branch rows |
| **`ORG_SCOPED_HEADER_ONLY` / Payload-Filtered** | Transaction/balance exports (`order_export`, `v2_order_v3_export`, `balance`, `cashin`, `warehouse_export`, etc.) accepting `filial_id` header and/or `filial_code`/`filial_codes[]` filters | Never rely on `filial_id` header alone (`F15`/`F22`); inspect returned `filial_id` / `filial_code` rows and partition downstream storage by `(filial_id, record_id)` |

## 2. Deployment-Owned Operational Infrastructure Blueprint

Before re-enabling live verification or runtime operation activation in future releases (`Phase 2+`), operators must provision deployment-owned infrastructure satisfying `F21`, `F26`–`F28`, `F31`–`F34`, and `F36`:

1. **Trusted Deployment-Owned Authorization (`LiveAuthorizationBoundary`):**
   - Session clearance tokens issued out-of-band by an authorized operator, HMAC-signed with deployment-controlled key material (not caller-supplied strings).
   - Bound to: environment category (`sandbox` vs `production`), canonical origin (`https://app-api.smartup.online`), tenant `project_code`, and approved `SMARTUP_FILIAL_ID` scope with strict TTL expiration and revocation list.
2. **Shared Incident State (`SharedIncidentStateStore` + Cross-Platform Lock):**
   - Persisted outside ephemeral AI agent container filesystems (e.g., PostgreSQL/Redis operational table or locked persistent volume with SQLite/file-level lock safety across Windows/Linux/macOS per `F31`/`F32`).
   - Any unexpected organization identifier halts the entire batch immediately and marks incident status suspended globally until explicit manual clearance.
3. **Private Capture Storage:**
   - Raw request/response JSON captures stay strictly outside Git (`raw_captures/`, encrypted/restricted storage) with PII/monetary redaction before generating public evidence digests.
4. **Execution-Time Contract Hashes & Trusted Evidence Review (`TrustedEvidenceAuthority`):**
   - Record exact `request_contract_hash`, `response_contract_hash`, and `operation_contract_hash` computed at test execution time (`F33`), never retroactively from later schema edits.
   - Require trusted reviewer signature (`review_status == "approved_by_reviewer"`), matching contract hash, sandbox validation prior to write promotion, and `confirmed_single_org` scope where org-sensitive (`F36`).
5. **Bounded Request Budgets & Approval Tokens:**
   - Retain `BOUNDED_PROBE_REGISTRY` (`1`-day date windows, `limit=1`, `max_requests=1` initial smoke probes) and keep write execution behind `assert_operation_allowed` requiring all independent controls simultaneously (`F34`).
6. **Public Alpha Posture:** `ALPHA_RUNTIME_ACTIVATION_ENABLED = False`, `enabled: false` on all 98 operations, and `ORG-INC-FD98750B16B3` preserved locked.
