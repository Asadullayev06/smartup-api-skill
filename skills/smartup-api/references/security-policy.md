# Security & Write Execution Policy

All security controls are enforced in Python (`src/smartup/security.py`, `src/smartup/auth.py`, `src/smartup/catalog.py`, and `src/smartup/read_verifier.py`), never by prompt text alone.

## Baseline controls
- **Read-only by default:** Write and destructive operations are blocked unless `allow_writes=True`, `environment in ("sandbox", "production")`, and all verification/approval controls pass.
- **Allowlist & host checks:** `validate_api_url()` allows `https://app-api.smartup.online` (or explicitly approved on-premise `https://` hosts) and blocks `http://`, retired hosts (`api.smartup.online`, `smartup.online`), and credential-bearing redirects. Legacy-host migration diagnostics live behind a separate, default-disabled `MigrationDiagnosticPolicy` (`F02`).
- **Library-level live opt-in (`F16`):** `SmartUpRuntimeConfig.__post_init__` and `run_read_verification()` enforce `sandbox` environment, `allow_writes=False`, valid HTTPS URL, explicit `filial_id`, and `live_tests_enabled=True` even on directly constructed config objects.
- **Antigravity proxy Basic Auth (`F20`):** In `SMARTUP_AUTH_MODE=proxy`, `SMARTUP_API_AUTH_USERNAME` and `SMARTUP_API_AUTH` are combined as standard `Basic base64(username:placeholder)` for host-scoped proxy substitution; never log or print `Authorization` headers or usernames.
- **Tenant & branch isolation (`F15`):** Explicit `filial_id` is mandatory; the read verifier inspects response rows for `multi_org_leak_detected` or `org_mismatch` and halts immediately on scope violations.
- **Sanitized reporting (`F17`):** Publishable verification reports emit structured `ErrorClassification` codes and field-path errors only—never raw server error text, usernames, org IDs, or business records.

- **Baseline write lock (`assert_operation_allowed`):** Alpha/offline builds keep `WRITE_EXECUTION_ENABLED = False` and `ALPHA_RUNTIME_ACTIVATION_ENABLED = False`; `assert_operation_allowed()` requires `allow_writes AND write_transport_enabled`, `TrustedApprovalBoundary`, and every bound field (`project_code`, `filial_id`, `contract_hash`, `nonce`).
- **Safe HTTP & redaction defaults:** Always set `follow_redirects=False`, inspect `HTTP 200` bodies for `APP_ERROR_JSON` (`error_code` / `errors[]`), redact secrets as `Basic [REDACTED]`, and respect active incident suspension `ORG-INC-FD98750B16B3`.
- **Mandatory 9-step write workflow (Phase 4):**
1. Resolve target entities and codes.
2. Validate input payload against hierarchical contracts (`src/smartup/contracts.py`) and permissions.
3. Generate an exact local diff preview.
4. Obtain explicit user approval.
5. Issue a short-lived, single-use `WriteApprovalToken` signed by `ApprovalAuthority` (HMAC-SHA256) bound to `actor` (`F03`), SHA-256 `payload_hash`, operation ID, tenant, `filial_code`, environment, and expiry, checked against durable SQLite replay protection (`ApprovalRegistry`, `F04`).
6. Execute once using `external_id` idempotency.
7. Verify result via read-back.
8. Reconcile partial (`successes[]`/`errors[]`) or unknown outcomes instead of blind-retrying.
9. Record a sanitized audit log.
