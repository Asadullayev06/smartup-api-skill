# Reference Applications (Offline Mock-Backed Demonstrations)

> [!IMPORTANT]
> **Mock-Backed Only — Not Production Integrations:** All three reference applications execute exclusively against `httpx.MockTransport` and local synthetic data while live SmartUp probing remains suspended (`ORG-INC-FD98750B16B3`) and write transport stays disabled. `PostgresSyncSimulator` models PostgreSQL DDL (`POSTGRES_DDL`) and `NUMERIC(18, 4)` exact Decimal reconciliation locally over SQLite (`storage_backend="sqlite_simulation"`, `postgres_live_verified=false`) unless tested separately against PostgreSQL CI.

## 1. Prerequisites & Installation

```bash
git clone https://github.com/Asadullayev06/smartup-api-skill.git
cd smartup-api-skill
uv sync --extra dev
```

---

## 2. Application A — SmartUp API Explorer (`smartup.apps.api_explorer`)

Search `97` documented operations offline (EN/RU/UZ), inspect full nested request/response contracts + verification caveats, and validate synthetic requests without any credentials or network transport.

```bash
uv run python -m smartup.apps.api_explorer --query "narx"
uv run python -m smartup.apps.api_explorer --inspect order_export
uv run python -m smartup.apps.api_explorer --synthetic-request product_photo_import
```

- **Expected output:** JSON results containing `execution_disabled: true`, `valid: true`, and full parameter metadata.
- **Failure example (`staff_export`):** Raises `ValueError: Operation 'staff_export' is unsupported`.

---

## 3. Application B — Product & Price Monitor (`smartup.apps.price_monitor`)

Tracks `(tenant_id, filial_id)`-isolated products (`v2_inventory_list`), paginates `price_type`, validates `product_price` (`inventory[]` quirk) with `Decimal` and currency keys, detects duplicate keys/incomplete snapshots, and renders a Markdown delta report.

```bash
uv run python -m smartup.apps.price_monitor --tenant-id synth_tenant --filial-id SYNTH_101
```

- **Expected output:** Markdown report starting with `# Synthetic Price Change Report`, listing `COMPLETE SNAPSHOT` and Decimal price rows (`001 | UZS | 00042 | 12500.50`).
- **Failure / safety cases tested (`F49`):**
  - Requires persisted `product_sync_runs` completeness (never defaults `products_sync_complete=True`); detects missing price types on empty exports; blocks completeness on unknown quota or missing currency (`UNKNOWN_CURRENCY`, never assuming `UZS`).
  - Partial/incomplete exports emit `WARNING: INCOMPLETE/PARTIAL SNAPSHOT — removals NOT confirmed`, compare against the most recent complete baseline only, and suppress confirmed additions/removals/price changes.
  - Cross-branch payload leaks raise `PermissionError`; duplicate `run_id` or malformed prices raise `ValueError`.

---

## 4. Application C — PostgreSQL Sync Simulator (`smartup.apps.postgres_sync`)

Demonstrates `(tenant_id, filial_id, stream_name)` checkpoint isolation, `source_manifest` + `raw_staging` + `fact_orders` upserts (`NUMERIC(18, 4)`), company-wide multi-filial `v2_order_list` modeling (`strict_single_branch` toggle), authorized-branch digest checks, generation tracking (`start_new_generation`), cursor-cycle/duplicate guards, transactional rollback, and exact F43/F50 reconciliation.

```bash
uv run python -m smartup.apps.postgres_sync --tenant-id synth_tenant --filial-id SYNTH_101
```

- **Expected output:** JSON summary with `"storage_backend": "sqlite_simulation"`, `"postgres_live_verified": false`, `"reconciled": true`, `"actual_total_amount": "12500.50"`.
- **Failure cases tested (`F42`, `F43`, `F50`):** Unauthorized `filial_id` or sibling branch leak raises `PermissionError`; cursor loops raise `RuntimeError`; post-completion `fact_orders` corruption returns `stale_or_corrupted_target`, changed branch sets return `scope_changed`, and incomplete/excess/mismatched totals return `reconciled: False` with explicit `reasons`.

---

## 5. Automated Tests & Cleanup

```bash
uv run pytest tests/unit/test_reference_apps.py -v
# If you passed --db-path /tmp/my_demo.db, remove it afterwards:
rm -f /tmp/my_demo.db
```
