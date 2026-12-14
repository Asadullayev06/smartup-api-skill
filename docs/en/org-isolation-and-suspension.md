# Organization Isolation, Live-Testing Suspension, and Administrator Checklist

> [!CAUTION]
> **Live verification is SUSPENDED (`org_scope_suspended = true`)** pending explicit SmartUp administrator review of the organization-scope mismatch observed on [`v2_order_list`](../../catalog/catalog.json). Treat the observation strictly as a **potential scope mismatch requiring investigation**, not as confirmed unauthorized disclosure. Do not execute authenticated SmartUp requests or attempt to clear the local incident lock until isolation is explicitly verified.

## 1. Observed Symptom and Official Context

During bounded Phase 0.2.1 live read probing of [`v2_order_list`](../../src/smartup/read_verifier.py) (`POST /b/anor/api/v2/mdeal/order$list`) with the configured `SMARTUP_FILIAL_ID` header:

1. The returned order row carried a `filial_id` value that did not match the configured single-organization `SMARTUP_FILIAL_ID`.
2. Reacquisition of official SmartUp documentation (`21.09.2026` portal release, `api-v2-list/order-list` and `guide/head-organization-vs-branch`) documents two critical facts:
   - **`v2_order_list` streams across all company branches:** *"The export is not limited to one filial: orders of every filial of the company are returned. Use the `filial_id` field of each row to tell them apart."*
   - **Head-organization sessions widen export scope:** When an integration account belongs to a head organization rather than a single branch, classic export endpoints export across all assigned branches unless filtered (and certain `_id` / `external_id` filters are ignored on head sessions).
3. Furthermore, eight passing company-level reference endpoints (`price_type`, `v2_inventory_list`, `v2_product_group_list`, `v2_product_type_list`, `v2_legal_person_list`, `v2_natural_person_list`, `v2_person_group_list`, `v2_person_type_list`) do not echo `filial_id` or `filial_code` in their rows because SmartUp scopes those master catalogs to the calling **company**, not to individual branches (`OrgScopeModel.COMPANY_GLOBAL_REFERENCE`).

Because an account-level head-organization attachment or shared company-wide credential cannot be distinguished client-side from unexpected cross-branch visibility without administrator confirmation, F21 requires a fail-closed local suspension.

## 2. Fail-Closed Persistent Suspension Mechanism (F21)

Implemented in [read_verifier.py](../../src/smartup/read_verifier.py) and [verify_reads.py](../../tools/verify_reads.py):

- **Private incident lock:** Stored outside git at `~/.cache/smartup-api-skill/org_scope_incident_lock.json` (overridable via `SMARTUP_INCIDENT_STATE_PATH`). Never committed to version control.
- **Sanitized lock contents:** Contains only schema version, `suspended: true`, opaque incident ID, UTC timestamp, `operation_id`, `path`, `classification`, transport mode, and sanitized summary (`zero` organization IDs, account names, or returned business records).
- **Concurrency & cross-process enforcement:** File-locked via `fcntl.flock` and written atomically via `os.replace`. Checked by [`assert_no_org_scope_suspension`](../../src/smartup/read_verifier.py) at the start of [`run_read_verification`](../../src/smartup/read_verifier.py) **and** inside the loop before every outbound HTTP call so concurrent batches stop immediately.
- **Authorized clearance gate:** [`clear_org_scope_suspension`](../../src/smartup/read_verifier.py) refuses to lift suspension unless `isolation_confirmed=True` (CLI `--confirm-isolation`), non-empty `--operator-id`, and non-empty `--review-note` are explicitly supplied.

## 3. Private Administrator Investigation Checklist

Before authorizing resumption of live read verification, the SmartUp tenant administrator must verify **offline inside SmartUp Admin** (never via automated enumeration):

- [ ] **External API account permissions:** Verify which SmartUp API user/token holds external API access flags and which roles/permissions are attached to that user.
- [ ] **Holding-level vs company-level access:** Confirm whether the account is attached at a holding/company level or restricted strictly to a single legal entity/test environment.
- [ ] **Organization (`company_id` / `filial_id`) vs branch identifiers:** Verify which identifier corresponds to the test **head organization** versus an individual **branch (filial)** (`SMARTUP_FILIAL_ID`), because `v2_order_list` returns rows tagged by row-level `filial_id` across all filials of the company.
- [ ] **Head-organization session behavior:** Confirm whether authenticating with the test credentials resolves to a **head-organization session** (which exports across multiple assigned branches on classic exports and streams all branches on `v2_order_list`) rather than a **branch-restricted session**.
- [ ] **`filial_id` and `filial_code` semantics:** Confirm whether `SMARTUP_FILIAL_ID` matches the expected test branch ID or head-org ID, and document the test branch's dedicated `filial_code` separately for endpoints requiring body-level branch scoping (`extra_cost_export`, `balance`, `inventory_balance_export_by_currency`).
- [ ] **Endpoint-specific organization filtering:** Confirm policy for endpoints documented as **all-filial company feeds** (`v2_order_list`, `v2_order_products_list`) versus **branch-isolated exports** (`order_export`, `v2_order_v3_export`, `cashin`, warehouse documents). Decide whether tests should restrict testing to single-branch sessions or explicitly filter/skip multi-branch feeds in test accounts.
- [ ] **Exclusive test-organization restriction:** Confirm in SmartUp administration that the verification user is bound **exclusively** to the designated synthetic/test organization (with no production branch attachments) before resetting the F21 suspension lock.

## 4. Ten Independent Verification Dimensions (F22)

Live and recorded checks never collapse into a single "verified" badge. [`compute_verification_dimensions`](../../src/smartup/read_verifier.py) tracks ten separate dimensions on every [`EndpointCheckResult`](../../src/smartup/read_verifier.py):

1. `authentication` (`authenticated`, `unauthenticated`, `forbidden`, `unknown`, `not_executed`)
2. `http_transport` (`ok_200`, `client_error`, `server_error`, `redirect_blocked`, `transport_error`, `not_executed`)
3. `response_envelope` (`valid`, `invalid`, `not_evaluated`)
4. `sampled_field_validation` (`passed`, `failed`, `inconclusive_empty`, `missing_contract`, `not_evaluated`)
5. `request_contract` (`bounded_spec_validated`, `probe_blocked`, `not_evaluated`)
6. `response_contract_completeness` (`source_reconciled`, `partial_unknowns`, `unreconciled`, `missing`)
7. `organization_scope` (`<OrgScopeModel>:<OrgScopeConfidence>`, separating `company_global_reference`, `multi_filial_company_stream`, `org_scoped_echoed`, `org_scoped_header_only`)
8. `pagination_completeness` (`single_page_verified`, `cursor_only_first_page`, `window_empty`, `unbounded_blocked`, `not_evaluated`)
9. `business_semantics` (`semantics_documented_live_sample_only`, `inconclusive`, `unverified`)
10. `permissions` (`authorized`, `forbidden`, `unauthenticated`, `unknown`)
