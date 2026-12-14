from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from smartup.catalog import load_catalog
from smartup.resources import get_packaged_resource_path

ROOT = Path(__file__).resolve().parents[2]
SKILL_DIR = ROOT / "skills" / "smartup-api"


def test_packaged_resources_exist_and_load_independently_f06() -> None:
    schema_path = get_packaged_resource_path("catalog.schema.json")
    catalog_path = get_packaged_resource_path("catalog.json")
    findings_path = get_packaged_resource_path("findings.json")

    assert "_data" in schema_path.parts
    assert "_data" in catalog_path.parts
    assert "_data" in findings_path.parts

    doc = load_catalog()
    assert len(doc.operations) == 98


def test_standalone_skill_portability_without_repo_f09(tmp_path: Path) -> None:
    copied_skill = tmp_path / "portable_skill"
    shutil.copytree(SKILL_DIR, copied_skill)

    # Validate skill catalog inside isolated copy using stdlib only (no repo PYTHONPATH)
    val_proc = subprocess.run(  # noqa: S603
        [
            sys.executable,
            str(copied_skill / "scripts" / "validate_catalog.py"),
            str(copied_skill / "assets" / "catalog.json"),
        ],
        cwd=tmp_path,
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert val_proc.returncode == 0, val_proc.stdout + val_proc.stderr
    assert "98 operations" in val_proc.stdout

    # Copy synthetic fixtures and test standalone compare_shapes.py
    old_f = tmp_path / "old.json"
    new_f = tmp_path / "new.json"
    old_f.write_text('{"order": [{"external_id": "E1", "amount": 100}]}', encoding="utf-8")
    new_f.write_text('{"order": [{"external_id": "E1", "amount": "100.00"}]}', encoding="utf-8")

    cmp_proc = subprocess.run(  # noqa: S603
        [
            sys.executable,
            str(copied_skill / "scripts" / "compare_shapes.py"),
            str(old_f),
            str(new_f),
            "--key",
            "order",
        ],
        cwd=tmp_path,
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    # Shape drift (number vs string) sets observed_shapes_match=false while semantic matches
    assert cmp_proc.returncode == 1, cmp_proc.stdout + cmp_proc.stderr
    assert '"semantic_values_match": true' in cmp_proc.stdout
    assert '"observed_shapes_match": false' in cmp_proc.stdout

    same_f = tmp_path / "same.json"
    same_f.write_text('{"order": [{"external_id": "E1", "amount": 100}]}', encoding="utf-8")
    cmp_ok = subprocess.run(  # noqa: S603
        [
            sys.executable,
            str(copied_skill / "scripts" / "compare_shapes.py"),
            str(old_f),
            str(same_f),
            "--key",
            "order",
        ],
        cwd=tmp_path,
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert cmp_ok.returncode == 0, cmp_ok.stdout + cmp_ok.stderr


def test_version_consistency_across_package_catalog_skill_and_docs_f30() -> None:
    import json
    import tomllib

    import yaml

    import smartup

    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    uv_lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    lock_pkg = next(
        p for p in uv_lock["package"] if p.get("name") == "smartup-api-skill"
    )
    assert pyproject["project"]["version"] == "0.3.0a1"
    assert lock_pkg["version"] == "0.3.0a1"
    assert smartup.__version__ == "0.3.0a1"

    cat = json.loads((ROOT / "catalog" / "catalog.json").read_text(encoding="utf-8"))
    assert cat["catalog_version"] == "0.3.0-alpha"

    skill_text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    end = skill_text.find("\n---\n", 4)
    skill_meta = yaml.safe_load(skill_text[4:end])
    assert skill_meta["metadata"]["version"] == "0.3.0-alpha"

    readme_text = (ROOT / "README.md").read_text(encoding="utf-8")
    changelog_text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "v0.3.0-alpha" in readme_text
    assert "## [0.3.0-alpha]" in changelog_text

