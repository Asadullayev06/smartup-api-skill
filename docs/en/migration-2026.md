# SmartUp API Host Migration (`2026-12-19`)

## Official Announcement & Timeline
- **Official channel post:** [t.me/smartupRU/1488](https://t.me/smartupRU/1488) announces migration to `https://app-api.smartup.online` and states old-address operation ends **`2026-12-19`**.
- **Scheduled release window:** [t.me/smartupRU/1486](https://t.me/smartupRU/1486) schedules the December 2026 release for `19.12.2026 23:00–02:00`.
- **Official API docs:** [api.greenwhite.uz](https://api.greenwhite.uz/) (`21.09.2026`) already defaults all `97` endpoints to `https://app-api.smartup.online`.
- **Announcement detail:** The Telegram notice mentions both `https://smartup.online` and `api.smartup.online` as legacy/old references while directing integrators to switch to `app-api.smartup.online`.

## Unauthenticated Network Observations (`2026-12-14`)
| Host | DNS (`8.8.8.8` & local) | TLS | Unauthenticated `HEAD` |
| --- | --- | --- | --- |
| `api.smartup.online` | `NXDOMAIN` (unresolvable) | N/A | N/A |
| `smartup.online` | `116.202.183.98` | TLSv1.3 (`*.smartup.online`) | `401` |
| `app-api.smartup.online` | `116.202.183.98` | TLSv1.3 (`*.smartup.online`, GlobalSign, valid `2026-01-08`–`2027-02-09`) | `401` |

- **Plain HTTP Redirect Warning:** `http://app-api.smartup.online/...` returns `302 Found` -> `https://app-api.smartup.online/...`. Integrations must enforce `https://` strictly so Basic Auth credentials are never transmitted before redirect.

## Phase 0.2 Verification Scope (Blocked Pending Credentials)
Because no authorized tenant credentials are available in Phase 0.1, authenticated compatibility, response parity, rate limits, and permission parity between `smartup.online` and `app-api.smartup.online` remain **unverified** and are scheduled for Phase 0.2 using read-only parity checks (`src/smartup/migration.py`).
