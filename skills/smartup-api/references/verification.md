# Verification Lifecycle & Release Gates

## Six-stage lifecycle
1. `discovered`: Observed in third-party or exploratory sources; never executable.
2. `officially_documented`: Reconciled against official SmartUp documentation (`api.greenwhite.uz`); still `enabled: false`.
3. `mock-tested`: Validated against synthetic JSON contracts and failure modes offline; still `enabled: false` for live use.
4. `live_read_tested` / `sandbox_write_tested`: Verified against an authorized live read or isolated sandbox write environment with recorded evidence.
5. `production-observed`: Confirmed against authorized production behavior with audit evidence.
6. `deprecated` / `unsupported`: Retired or confirmed absent (e.g., `staff_export` returning HTTP `404`).

## Governance invariant
Verification evidence (`verification_evidence[]`) is stored and validated **separately** from `verification_status`. Manually editing `verification_status` never unlocks execution: `catalog.py` rejects `enabled: true` unless `official_verified == true`, `live_verified == true`, and passing runtime evidence records exist (plus `approval_required`, `sandbox_verified`, and `readback_verified` for writes).
