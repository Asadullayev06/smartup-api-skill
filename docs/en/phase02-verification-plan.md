# Phase 0.2.1 Verification Plan & Proxy Auth Runbook

## 1. Environment & Antigravity Network Secret Setup
Phase 0.2.1 uses Antigravity's **Network secrets** proxy mode (`SMARTUP_AUTH_MODE=proxy`) so real Basic Auth credentials never enter shell history, logs, or repository files:

- `SMARTUP_AUTH_MODE=proxy`
- `SMARTUP_API_AUTH`: Antigravity Basic Auth secret placeholder (scoped exclusively to `app-api.smartup.online`)
- `SMARTUP_API_AUTH_USERNAME`: Account username paired with `SMARTUP_API_AUTH`
- `SMARTUP_BASE_URL=https://app-api.smartup.online`
- `SMARTUP_FILIAL_ID`: Authorized non-production sandbox organization/branch ID
- `SMARTUP_ENVIRONMENT=sandbox`
- `SMARTUP_LIVE_TESTS=1`
- `SMARTUP_ALLOW_WRITES=false`
- `SMARTUP_TIMEZONE=Asia/Tashkent`

In `proxy` mode, `src/smartup/auth.py` constructs `Authorization: Basic base64(SMARTUP_API_AUTH_USERNAME:SMARTUP_API_AUTH)` (or preserves a pre-formatted `Basic <token>` when no username variable is used) so the Antigravity egress proxy swaps the secret placeholder cleanly on outbound HTTPS traffic to `app-api.smartup.online` (`F20`).

## 2. Ordered Verification Procedure
1. **Preflight (non-sensitive):** `uv run python tools/verify_reads.py --check-env`
2. **First authorized low-volume probe (`price_type`, max 1 request):**
   ```bash
   uv run python tools/verify_reads.py --run --ops price_type --project-code-strategy doc_example --max-requests 1
   ```
3. **Progressive bounded read verification (`54` read endpoints):**
   Run in small prioritized batches using explicit bounded probe specs (`BOUNDED_PROBE_REGISTRY`, `F14`), respecting `--min-remaining-quota 20`, halting on unsafe conditions (`F18`), and saving sanitized reports strictly outside Git (`captures/`, gitignored).
4. **Reconcile outcomes into `catalog/read_verification_matrix.json`:**
   - Only `passed` when authenticated (`200`), valid envelope, hierarchical field contract validated (`row_count > 0`), and no org-scope mismatch.
   - Empty `[]` collections with valid envelope and quota are recorded as `inconclusive` (never `passed`).
   - `401`/`403`, access refusals, or missing bounded filter inputs (`probe_blocked`) are recorded as `blocked`.
   - CLI returns exit `0` **only** when `passed > 0` with `0` failed and `0` blocked (`1`=failed, `2`=blocked, `3`=all inconclusive/skipped).
