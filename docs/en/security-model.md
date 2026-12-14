# Security Model

All security invariants in `src/smartup/security.py` and `src/smartup/catalog.py` are enforced programmatically:

1. **Read-only by default:** `assert_operation_allowed` blocks write and destructive operations unless `allow_writes=True` is explicitly passed and all verification controls are satisfied.
2. **No arbitrary endpoints:** Only operations present in the validated catalog with `enabled=True`, `official_verified=True`, `live_verified=True`, and passing runtime `verification_evidence[]` can execute.
3. **Strict host & TLS validation:** `validate_api_url` allows `https://app-api.smartup.online` by default, rejects `http://`, rejects retired hosts (`api.smartup.online`, `smartup.online`), rejects embedded URL credentials, and blocks non-443 ports unless explicitly allowlisted.
4. **Redirect safety:** `validate_redirect_target` rejects credential-bearing redirects, HTTP downgrades, and cross-origin redirects.
5. **Tenant & branch isolation:** Explicit `tenant` and `filial_code` are mandatory on execution checks.
6. **Single-use bound write approvals:** `ApprovalRegistry.verify_and_consume` checks token expiry (UTC-aware), replay protection (`consumed_ids`), operation ID, tenant, branch, environment, and canonical SHA-256 payload hash.
7. **Secret redaction & prompt-injection defense:** `redact_secrets` and `sanitize_error_message` scrub `Basic`/`Bearer` headers and JSON secret fields; `frame_untrusted_payload` strips control characters and instruction-tag markup from API responses.
