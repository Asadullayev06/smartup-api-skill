"""Packaged resource resolution for installed wheels and source checkouts (F06)."""

from __future__ import annotations

import json
from importlib.resources import files
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]


def get_packaged_resource_path(relative_path: str) -> Path:
    """Resolve a data file from installed package resources, with repo checkout fallback."""
    pkg_candidate = Path(str(files("smartup").joinpath("_data").joinpath(relative_path)))
    if pkg_candidate.exists():
        return pkg_candidate

    repo_fallbacks = {
        "catalog.schema.json": _REPO_ROOT / "schemas" / "catalog.schema.json",
        "catalog.json": _REPO_ROOT / "catalog" / "catalog.json",
        "findings.json": _REPO_ROOT / "catalog" / "findings.json",
    }
    if relative_path in repo_fallbacks and repo_fallbacks[relative_path].exists():
        return repo_fallbacks[relative_path]

    raise FileNotFoundError(
        f"Packaged SmartUp resource '{relative_path}' not found in wheel or repository"
    )


def load_packaged_json(relative_path: str) -> Any:
    """Load JSON data from packaged SmartUp resources."""
    path = get_packaged_resource_path(relative_path)
    return json.loads(path.read_text(encoding="utf-8"))
