# SmartUp API Module Reference: `logistics`

Generated from `catalog/catalog.json` (`4` operations, all HTTP `POST`, `enabled: false`).
Use `scripts/search_api.py --show <operation_id>` for full field schemas.

| Operation ID | Risk | Gen | Path | Pagination | Status | Key Params |
| --- | --- | --- | --- | --- | --- | --- |
| `logistics` | `read` | `classic` | `/b/trade/txs/tdeal/logistics$export` | `none` | `officially_documented` | `logistics_id`, `external_id`, `delivery_date`, `expeditor_code` |
| `logistics_attach_cash_register` | `write` | `classic` | `/b/trade/txs/tdeal/logistics$attach_cash_register` | `none` | `officially_documented` | `data` |
| `logistics_detach_cash_register` | `destructive` | `classic` | `/b/trade/txs/tdeal/logistics$detach_cash_register` | `none` | `officially_documented` | `vans` |
| `logistics_import` | `write` | `classic` | `/b/trade/txs/tdeal/logistics$import` | `none` | `officially_documented` | `logistics` |
