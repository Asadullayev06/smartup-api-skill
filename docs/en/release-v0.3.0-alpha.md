# Release Candidate `v0.3.0-alpha` (`0.3.0a1`)

> [!IMPORTANT]
> **Manual Release Gate:** Release artifacts are staged locally for verification only. Do **not** publish a GitHub Release, push tags, or merge PR `#1` until the repository owner reviews CI, verifies checksums, and explicitly authorizes publication. Live SmartUp API probing remains **suspended** under `F21` (`ORG-INC-FD98750B16B3`).

## Alpha Scope & Limitations (`v0.3.0-alpha`)

This public alpha is a **knowledge-only, integration-design, and offline contract-verification toolkit**:

- `97` official endpoints (`1,366` request / `2,381` response fields) discovered and source-reconciled; `258` ambiguous-leaf fields across `43` operations are explicitly marked `uncertain` (`F37`).
- `8` operations retain historical Phase 0.2.1 sampled response observations (`historical_unbound`); full production-ready contract verification remains `0 / 97`.
- **All `98` catalog operations are `enabled: false`**, default runtime activation is disabled (`F36`), live verification requires `LiveAuthorizationBoundary` clearance and remains suspended (`F21`/`F32`), and write execution is disabled (`F34`).
- Custom MCP server and live operational SDK writes remain planned for later phases.

## Version Alignment (`F30`)

| Component | Identifier | Value |
| --- | --- | --- |
| Public Git Tag / Skill Release | `CHANGELOG.md`, `SKILL.md`, `README.md`, `catalog/catalog.json` | `v0.3.0-alpha` / `0.3.0-alpha` |
| PEP 440 Python Distribution | `pyproject.toml`, `uv.lock`, `smartup.__version__` | `0.3.0a1` |

## Release Artifacts (`dist/`, gitignored)

Built reproducibly from the final committed source revision:

1. **Python Wheel:** `smartup_api_skill-0.3.0a1-py3-none-any.whl`
2. **Python Source Distribution:** `smartup_api_skill-0.3.0a1.tar.gz`
3. **Standalone Agent Skill Archive:** `smartup-api-skill-v0.3.0-alpha.zip`
4. **Checksum Manifest:** `SHA256SUMS.txt` covering all three distribution archives.

## Clean Installation & Archive Inspection Instructions

### 1. Inspect Archive Contents & Verify SHA-256 Checksums

```bash
sha256sum -c dist/SHA256SUMS.txt
unzip -l dist/smartup-api-skill-v0.3.0-alpha.zip
tar -tzf dist/smartup_api_skill-0.3.0a1.tar.gz
```

Confirm zero credentials, `.env` files, `raw_captures/`, `captures/`, or private incident markers appear in any archive.

### 2. Clean Wheel Installation (Isolated Virtual Environment)

```bash
python3 -m venv /tmp/verify-wheel-env
/tmp/verify-wheel-env/bin/pip install --no-deps --force-reinstall dist/smartup_api_skill-0.3.0a1-py3-none-any.whl
# Or with runtime dependencies installed:
/tmp/verify-wheel-env/bin/pip install dist/smartup_api_skill-0.3.0a1-py3-none-any.whl
/tmp/verify-wheel-env/bin/python -c "
import smartup
assert smartup.__version__ == '0.3.0a1'
doc = smartup.load_catalog()
assert len(doc.operations) == 98
assert all(not op.enabled for op in doc.operations)
print('Clean wheel verified:', smartup.__version__, len(doc.operations))
"
```

### 3. Clean Standalone Agent Skill Installation (Zero Dependencies)

```bash
unzip -q dist/smartup-api-skill-v0.3.0-alpha.zip -d /tmp/verify-skill-dir
python3 /tmp/verify-skill-dir/smartup-api/scripts/validate_catalog.py /tmp/verify-skill-dir/smartup-api/assets/catalog.json
python3 /tmp/verify-skill-dir/smartup-api/scripts/compare_shapes.py \
  examples/synthetic/old_order_export.json examples/synthetic/new_order_export.json --key order
```
