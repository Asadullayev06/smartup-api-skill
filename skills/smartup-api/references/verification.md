# Verification Lifecycle & Release Gates

## Six-stage lifecycle
1. `discovered`: Observed in third-party or exploratory sources; never executable.
2. `officially_documented`: Reconciled against official SmartUp docs (`api.greenwhite.uz`); still `enabled: false`.
3. `mock-tested`: Validated against synthetic JSON contracts and failure modes offline; still `enabled: false` for live use.
4. `live_read_tested` / `sandbox_write_tested`: Verified against an authorized live read or isolated sandbox write environment with contract-bound evidence.
5. `production-observed`: Confirmed against authorized production behavior with audit evidence.
6. `deprecated` / `unsupported`: Retired or confirmed absent (e.g., `staff_export` returning HTTP `404`).

## Governance & evidence integrity (`F05`, `F11`, `F13`)
- Verification evidence (`verification_evidence[]`) is stored and validated **separately** from `verification_status`.
- Live/sandbox verification records must bind `fixture_hash`, `contract_hash` (SHA-256 over the operation's `path`, `http_method`, `api_version`, `required_authentication`, `request_schema`, and `response_schema`), and `evidence_hash`. Mutating a contract invalidates stale evidence automatically.
- Read verification distinguishes authentication success (`auth_outcome`), `envelope_valid`, hierarchical `field_contract_valid`, `org_scope_confidence`, and `verification_confidence`. Empty `0`-row responses are `inconclusive` (never `passed`), and `401`/`403`/access refusals are `blocked`.
