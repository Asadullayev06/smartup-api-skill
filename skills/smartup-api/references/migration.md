# SmartUp API Host Migration (2026-12-19)

Checked: `2026-12-14`

## Summary of verified facts
- **New canonical base URL:** `https://app-api.smartup.online`
- **Retired / legacy addresses:** `https://api.smartup.online` and `https://smartup.online`
- **Official deadline:** `2026-12-19` (official announcement: [t.me/smartupRU/1488](https://t.me/smartupRU/1488), alongside release window `19.12.2026 23:00–02:00` in [t.me/smartupRU/1486](https://t.me/smartupRU/1486))
- **Official docs alignment:** `https://api.greenwhite.uz/` (release `21.09.2026`) already uses `https://app-api.smartup.online` across all 97 documented endpoints.

## Network & TLS observations (`2026-12-14`, unauthenticated)
- `api.smartup.online`: DNS resolution fails (`NXDOMAIN` via system DNS and `8.8.8.8`).
- `smartup.online`: Resolves to `116.202.183.98`, TLSv1.3 (`*.smartup.online`), returns HTTP `401` on unauthenticated `HEAD /b/trade/txs/tdeal/order$export`.
- `app-api.smartup.online`: Resolves to `116.202.183.98`, TLSv1.3 (`TLS_AES_256_GCM_SHA384`, GlobalSign GCC R6 AlphaSSL CA 2025, SAN `*.smartup.online` + `smartup.online`, valid `2026-01-08` to `2027-02-09`).
- **HTTP redirect hazard:** `http://app-api.smartup.online/...` responds `302 Found` to `https://app-api.smartup.online/...`. Clients must reject plain `http://` URLs and must never forward credentials across redirects.
- **Unauthenticated `401` headers:** Includes `X-Frame-Options: SAMEORIGIN`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, `Cross-Origin-Opener-Policy: same-origin`, `Cross-Origin-Resource-Policy: same-origin`, and `Content-Type: text/plain;charset=UTF-8`.

## Phase 0.2.1 Verification Status (`app-api.smartup.online`)
- **Verified live on `app-api.smartup.online`:** Antigravity Basic Auth proxy mode, `project_code=trade` routing across `/b/anor/...` routes (`project_code=anor` returned `401`), and `8` full-contract read endpoints (`price_type$export` + `7` `v2-$list` feeds) + `32` empty-window envelope checks.
- **Confirmed discrepancies (`API-D11`):** `count`, `limits.*`, and `$list` `*_id` fields return as numeric strings (or `""` when `has_limit="N"`).
- **Remaining unverified items:** Authenticated legacy-host `smartup.online` parity (intentionally disabled in this session by `MigrationDiagnosticPolicy`), populated row payloads for the `32` empty-window classic exports, and post-`2026-12-19` re-verification.

## Cutover checklist
1. Update all integration base URLs to `https://app-api.smartup.online` (or explicitly approved on-premise `https://` host).
2. Run semantic read-only parity checks (`scripts/compare_shapes.py` / `compare_captures_semantic`) on sanitized local captures before `2026-12-19`; never execute duplicate writes across old and new hosts.
3. Re-verify TLS, quotas (`limits.left_limit_quant`), and scheduled jobs after the `2026-12-19 23:00–02:00` release window.
