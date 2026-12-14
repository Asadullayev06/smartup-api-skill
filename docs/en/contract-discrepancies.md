# SmartUp API Contract Discrepancies & Findings (`F01`–`F10`)

Tracked in machine-readable form at [../../catalog/findings.json](../../catalog/findings.json).

| ID | Finding | Scope | Resolution in Phase 0.2 |
| --- | --- | --- | --- |
| **F01** | `project_code` header vs `/b/<project>/` path mismatch (`73` doc examples list `project_code=trade` on `/b/anor/...` routes) | `73` endpoints | `resolve_project_code` (`path` vs `doc_example`) + `--project-code-strategy` probe in [tools/verify_reads.py](../../tools/verify_reads.py) |
| **F02** | `price_type$export` returns `{count, data}`, not `{price_type[]}` | `1` endpoint | Corrected catalog `primary_collection_key="data"`, `has_limits_object=false`, and added contract tests |
| **F03** | `product_price$export` under `/api/v2/` still returns `{inventory[]}` without `data`/`meta` or `limits` | `1` endpoint | Corrected catalog envelope metadata and regression tests |
| **F04** | `17` endpoints omit the top-level `limits` object (`v2 $list`, `v2 :export`, `marking_code`, `equipment_balance`, `price_type`, `product_price`, `visit:aggregated_export`) | `17` endpoints | `classify_read_response` treats `limits` as optional per operation metadata |
| **F05** | `5` exports silently apply a 30-day `modified_on` default window when identifying filters are omitted | `5` endpoints | `build_bounded_read_payload` always generates bounded 1-day date filters |
| **F06** | Head-organization sessions silently ignore `external_id` / `_id` filters on classic exports | `12+` endpoints | Runtime config enforces explicit `SMARTUP_FILIAL_ID` isolation |
| **F07** | External-access flag exemptions (`13` endpoints) and blocked login lists (`mr/inventory`, `mkf/product_price`) | `15` endpoints | `classify_read_response` classifies `401`/`403`/text refusals as `blocked` |
| **F08** | Date format outliers (`visit:aggregated_export` `DD/MM/YYYY`, `reconciliation_acts:export` `yyyy-mm-ddThh24:mi:ss`) | `6` endpoints | Endpoint-aware formatting in `build_bounded_read_payload` using `SMARTUP_TIMEZONE` |
| **F09** | HTTP `200` application-level errors (`error_code`/`error`/`errors[]`/plain text) and `Skip` mode omission | All `97` | `classify_read_response` rejects HTTP-200 errors and classifies `0`-row passes as `inconclusive` |
| **F10** | Legacy host retirement (`api.smartup.online` `NXDOMAIN`, `smartup.online` retires `2026-12-19`) & `http://` `302` redirect hazard | All `97` | HTTPS-only host allowlist, `follow_redirects=False`, and Antigravity proxy auth support |
