# Verification Lifecycle

SmartUp API operations progress through six explicit stages:

1. `discovered` — candidate observed in external/community code; `enabled: false`.
2. `officially_documented` — reconciled against official SmartUp docs (`api.greenwhite.uz`); `enabled: false`.
3. `mock-tested` — verified offline against synthetic fixtures and error envelopes; `enabled: false`.
4. `live_read_tested` / `sandbox_write_tested` — verified against authorized live read or isolated sandbox write environments with recorded evidence.
5. `production-observed` — confirmed in authorized production runs.
6. `deprecated` / `unsupported` — retired or confirmed absent (`staff_export`).

`catalog.py` enforces separation between `verification_status` and `verification_evidence[]`: editing `verification_status` alone without matching `official_verified`, `live_verified`, and passing `verification_evidence[]` records fails validation immediately.
