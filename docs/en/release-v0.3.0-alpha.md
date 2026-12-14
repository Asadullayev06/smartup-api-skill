# Release Candidate `v0.3.0-alpha` (`0.3.0a1`)

> [!IMPORTANT]
> **Manual Release Gate:** Release artifacts are staged locally for verification only. Do **not** publish a GitHub Release, push tags, or merge PR `#1` until the repository owner reviews CI, verifies checksums, and explicitly authorizes publication. Live SmartUp API probing remains **suspended** under `F21`.

## Version Alignment (F30)

| Component | Identifier | Value |
| --- | --- | --- |
| Public Git Tag / Skill Release | `CHANGELOG.md`, `SKILL.md`, `README.md`, `catalog/catalog.json` | `v0.3.0-alpha` / `0.3.0-alpha` |
| PEP 440 Python Distribution | `pyproject.toml`, `uv.lock`, `smartup.__version__` | `0.3.0a1` |

## Release Artifacts (`dist/`, gitignored)

Built reproducibly from the clean source tree:

1. **Python Wheel:** `smartup_api_skill-0.3.0a1-py3-none-any.whl`
2. **Python Source Distribution:** `smartup_api_skill-0.3.0a1.tar.gz`
3. **Standalone Agent Skill Archive:** `smartup-api-skill-v0.3.0-alpha.zip`
4. **Checksum Manifest:** `SHA256SUMS.txt` covering all three distribution archives.

## Clean Installation Verification Instructions

### 1. Verify SHA-256 Checksums

```bash
sha256sum -c dist/SHA256SUMS.txt
```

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
