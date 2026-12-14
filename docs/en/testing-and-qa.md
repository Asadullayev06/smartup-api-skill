# Testing & Quality Assurance

## Test Categories
- `tests/unit/`: Catalog schema/governance rules, security primitives, migration comparison, and discovery reconciliation.
- `tests/contract/`: Synthetic SmartUp API contract tests (Classic `{<entity>, limits}`, HTTP 200 business errors, import partial success & Skip-mode count mismatches, v2 List cursor headers, v2 `price_type` vs `product_price` envelopes, v3 `page_number`, date format outliers).
- `tests/security/`: Retired host rejection, credential-bearing redirect rejection, secret redaction, prompt injection resistance, replay/expired/tampered write approval rejection, and unverified operation refusal.
- `tests/integration/`: Opt-in live/sandbox skeleton (`@pytest.mark.integration`), strictly skipped unless `SMARTUP_LIVE_TESTS=1` and authorized credentials exist. Production writes are never executed in tests.
- `tests/evaluations/`: Offline AI agent evaluation suite across **English, Russian, and Uzbek** prompts covering endpoint selection, parameter construction, business terminology, unknown endpoints, read vs write classification, approval gating, unsafe refusal, and error recovery.

## Running Checks
```bash
uv run pytest
uv run ruff check .
uv run mypy
python tools/sync_skill_assets.py --check
python tools/check_docs.py
python tools/secret_scan.py
```
