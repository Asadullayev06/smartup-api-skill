## Summary
Describe the change and reference any related issue.

## Checklist
- [ ] All offline tests pass (`pytest`).
- [ ] Type checking (`mypy`) and linting (`ruff check .`) pass.
- [ ] Catalog & skill asset sync verified (`python tools/sync_skill_assets.py --check`).
- [ ] Documentation links and `SKILL.md` frontmatter checked (`python tools/check_docs.py`).
- [ ] Secret scan clean (`python tools/secret_scan.py`).
- [ ] No real credentials, company-specific identifiers, customer records, or verbatim vendor prose added.
- [ ] Any endpoint verification update includes reproducible evidence (never status-only promotion).
