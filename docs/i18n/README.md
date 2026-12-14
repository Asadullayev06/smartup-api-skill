# Documentation Internationalization & Website Structure (`docs/i18n`)

| Locale | Folder | Status | Entry Point |
| --- | --- | --- | --- |
| English (`en`) | `docs/en/` | **Canonical complete reference** (User guides, 14 recipes, API index, platforms, evals, security, architecture) | [User Guide](../en/user-guide/README.md) |
| Russian (`ru`) | `docs/ru/` | **Landing hub + offline search & eval coverage**; full chapter mirrors planned in Phase 2+ | [Русский раздел](../ru/README.md) |
| Uzbek (`uz`) | `docs/uz/` | **Landing hub + offline search & eval coverage**; full chapter mirrors planned in Phase 2+ | [O'zbekcha bo'lim](../uz/README.md) |

- Multilingual static-site build metadata lives at the repository root in [mkdocs.yml](../../mkdocs.yml).
- Translation contributors should mirror the filenames under `docs/en/` and preserve relative links to `../../catalog/` and `../../SECURITY.md`.
