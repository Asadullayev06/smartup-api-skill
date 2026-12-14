# Security Policy

## Scope & Guarantees
This project enforces security controls **programmatically in Python** (`src/smartup/security.py` and `src/smartup/catalog.py`) rather than relying solely on AI system instructions:
- Read-only execution by default; write/destructive endpoints remain `enabled: false` until verified.
- Strict HTTPS-only host allowlist (`https://app-api.smartup.online` default); retired hosts (`api.smartup.online`, `smartup.online`) and plain `http://` are rejected.
- Credential-bearing redirects and cross-origin redirects are blocked.
- Explicit tenant and `filial_code` context required.
- Write operations require a single-use, expiring `WriteApprovalToken` bound to payload SHA-256 hash, operation ID, tenant, branch, environment, and actor.
- API responses and errors are treated as untrusted data, stripped of control characters/prompt-injection tags, and redacted of secrets before logging.

## Reporting a Vulnerability
If you discover a security flaw in this repository (e.g., an approval bypass, secret leak, host-validation bypass, or prompt-injection vulnerability):
- **Do not** open a public issue with exploit details or sensitive payloads.
- Open a private GitHub Security Advisory on `Asadullayev06/smartup-api-skill` (or contact the maintainer privately) with reproduction steps and impact.
- We will acknowledge receipt within 72 hours and coordinate a fix before public disclosure.

## Operational Prohibitions
- Never test against production SmartUp tenants using write endpoints.
- Never commit `.env` files, Basic Auth headers, or raw production API dumps.
