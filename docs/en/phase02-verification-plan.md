# Phase 0.2 Verification Plan & Proxy Auth Runbook

## 1. Environment & Antigravity Network Secret Setup
Phase 0.2 uses Antigravity's **Network secrets** proxy mode (`SMARTUP_AUTH_MODE=proxy`) so real Basic Auth credentials never enter shell history, logs, or repository files:

- `SMARTUP_AUTH_MODE=proxy`
- `SMARTUP_API_AUTH`: Antigravity Basic Auth network secret placeholder (scoped exclusively to `app-api.smartup.online`)
- `SMARTUP_BASE_URL=https://app-api.smartup.online`
- `SMARTUP_FILIAL_ID`: Authorized non-production sandbox organization/branch ID
- `SMARTUP_ENVIRONMENT=sandbox`
- `SMARTUP_LIVE_TESTS=1`
- `SMARTUP_ALLOW_WRITES=false`
- `SMARTUP_TIMEZONE=Asia/Tashkent`

In `proxy` mode, `src/smartup/auth.py` does **not** require `SMARTUP_USERNAME` or `SMARTUP_PASSWORD` and never manually base64-encodes the `SMARTUP_API_AUTH` placeholder (passing `Authorization: Basic <placeholder>` or the prefixed value directly for proxy substitution).

## 2. Ordered Verification Procedure
1. **Preflight (non-sensitive):** `python tools/verify_reads.py --check-env`
2. **Low-volume `project_code` probe (`F01`):**
   ```bash
   python tools/verify_reads.py --run --ops price_type room --project-code-strategy path --max-requests 2
   ```
   Compare `path` (`anor`) vs `doc_example` (`trade`) on `/b/anor/...` routes.
3. **Progressive bounded read verification (`54` read endpoints):**
   Run in priority batches (`P0` refs -> `P1` stock/prices -> `P2` v2/v3 -> `P3` documents/merchandising) with `--min-remaining-quota 20`, saving sanitized output outside Git (e.g., `captures/phase02_matrix.json`, gitignored).
4. **Reconcile outcomes into `catalog/read_verification_matrix.json`:**
   - Only `passed` when HTTP `200`, valid JSON envelope, zero error keys, and `row_count > 0`.
   - Empty `[]` collections are recorded as `inconclusive` (never `passed`).
   - `401`/`403` or access refusals are recorded as `blocked`.
