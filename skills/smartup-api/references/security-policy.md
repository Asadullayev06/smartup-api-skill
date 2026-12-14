# Security & Write Execution Policy

All security controls are enforced in Python (`src/smartup/security.py` and `src/smartup/catalog.py`), never by prompt text alone.

## Baseline controls
- **Read-only by default:** Write and destructive operations are blocked unless explicitly enabled after sandbox verification and approval.
- **Allowlist & host checks:** Only `https://app-api.smartup.online` (or explicitly approved on-premise `https://` hosts) is permitted. `http://`, retired hosts (`api.smartup.online`, `smartup.online`), and credential-bearing redirects are blocked.
- **Proxy credential mode (`SMARTUP_AUTH_MODE=proxy`):** In Antigravity environments with host-scoped Network Secrets, pass `SMARTUP_API_AUTH` directly without `SMARTUP_USERNAME`/`SMARTUP_PASSWORD`, never base64-encode the placeholder manually, and never log `Authorization` headers.
- **Tenant & branch isolation:** Explicit tenant and `filial_code` are mandatory; branchless head-session defaults are disallowed.
- **Redaction & untrusted data:** Credentials, `Authorization` headers, and secret fields are redacted before logs/errors. API responses are wrapped as untrusted passive data with prompt-injection tag filtering.

## Mandatory 9-step write workflow (Phase 4)
1. Resolve target entities and codes.
2. Validate input payload and permissions.
3. Generate an exact local diff preview.
4. Obtain explicit user approval.
5. Bind single-use `WriteApprovalToken` to SHA-256 payload hash, operation ID, tenant, `filial_code`, environment, actor, and expiry.
6. Execute once using `external_id` idempotency.
7. Verify result via read-back.
8. Reconcile partial (`successes[]`/`errors[]`) or unknown outcomes instead of blind-retrying.
9. Record a sanitized audit log.
