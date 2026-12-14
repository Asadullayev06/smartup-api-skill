# Contributing to SmartUp API Skill

Thank you for helping improve this open-source SmartUp API integration toolkit!

## Core Rules
1. **No secrets or real tenant data:** Never commit passwords, tokens, authorization headers, internal company domains, customer TINs, real order records, or raw production captures. Use synthetic values (`SYN-001`, `ORG-001`, `15.01.2026`) only.
2. **Evidence first:** Every new endpoint, field, or contract correction must cite either:
   - Official documentation (`https://api.greenwhite.uz/#/<page>` with release date), or
   - Reproducible authorized test evidence (redacted environment, date, outcome), or
   - Clearly labeled third-party observation (`source_kind: "third-party-implementation"`, which must stay disabled).
3. **Respect copyright & redistribution boundaries:** Do not copy official SmartUp prose or example payloads verbatim. Write original technical explanations and minimal synthetic examples, and link to official pages.
4. **Never unlock unverified writes:** Write or destructive operations cannot be enabled without `official_verified: true`, `live_verified: true`, `approval_required: true`, `sandbox_verified: true`, `readback_verified: true`, and passing runtime `verification_evidence[]`.

## Development Workflow

```bash
uv sync --extra dev
uv run pytest
uv run ruff check .
uv run mypy
python tools/sync_skill_assets.py --check
python tools/check_docs.py
python tools/secret_scan.py
```

If you edit `catalog/catalog.json`, regenerate the skill index:

```bash
python tools/sync_skill_assets.py
```

## Issue & PR Expectations
- Use the dedicated issue templates in `.github/ISSUE_TEMPLATE/` for endpoint discoveries, contract corrections, or verified integration results.
- Keep pull requests focused and ensure all CI checks pass before requesting review.
