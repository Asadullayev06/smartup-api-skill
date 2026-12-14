# Changelog

All notable changes to this project will be documented in this file.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and Semantic Versioning prerelease tags.

## [Unreleased] - Phase 0.2

### Added
- Added Antigravity proxy credential support (`SMARTUP_AUTH_MODE=proxy` via `SMARTUP_API_AUTH`, without requiring `SMARTUP_USERNAME`/`SMARTUP_PASSWORD`) and runtime environment diagnostics in `src/smartup/auth.py`.
- Added bounded, read-only Phase 0.2 verification harness (`src/smartup/read_verifier.py`) and CLI (`tools/verify_reads.py`) with `httpx` (`verify=True`, `follow_redirects=False`), quota-floor protection, and strict `passed`/`failed`/`blocked`/`skipped`/`inconclusive` classification.
- Formalized contract & migration findings `F01`–`F10` in `catalog/findings.json` and `docs/en/contract-discrepancies.md`.
- Added `54`-operation Phase 0.2 read verification matrix (`catalog/read_verification_matrix.json`), verification plan (`docs/en/phase02-verification-plan.md`), and mock-transport regression tests.

## [0.2.0-alpha] - 2026-12-14

### Added
- Initialized full open-source repository structure (`catalog/`, `schemas/`, `skills/smartup-api/`, `src/smartup/`, `docs/`, `examples/`, `tests/`, `tools/`, `.github/`).
- Added Draft 2020-12 JSON Schemas (`schemas/catalog.schema.json`, `schemas/skill_catalog.schema.json`) and strict Pydantic v2 models (`src/smartup/models.py`).
- Reconciled `catalog/catalog.json` against official SmartUp API documentation (`21.09.2026`): `97` officially documented operations (`54` read, `35` write, `8` destructive) plus `1` confirmed unsupported third-party candidate (`staff_export`). All operations remain `enabled: false` pending live verification.
- Added structured migration analysis (`catalog/migration.json`, `docs/en/migration-2026.md`) and official MCP connector investigation (`catalog/mcp_official.json`, `docs/en/mcp-connector-analysis.md`).
- Added programmatic security controls (`src/smartup/security.py`): HTTPS host allowlist, retired-host blocking, redirect checks, secret redaction, prompt-injection payload framing, and single-use bound `WriteApprovalToken`.
- Added offline test suite covering unit, synthetic contract, security, opt-in integration skip gates, and EN/RU/UZ AI agent evaluations.
- Added GitHub Actions CI workflow, issue templates, PR template, security policy, contributing guide, roadmap, and MIT license.

### Fixed
- Fixed UTF-8 file reading in offline shape comparison and validation scripts on Windows.
- Fixed governance loophole in `0.1.0`/`0.2.0-alpha` starter validator so manually altering `verification_status` without runtime `verification_evidence` can no longer pass validation for enabled operations.
- Corrected `price_type$export` documented envelope expectation from `{price_type[]}` (third-party assumption) to `{count, data}` per official documentation.
