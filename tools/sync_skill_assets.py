"""Synchronize or verify compact Skill assets and packaged data from canonical sources."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CANONICAL_CATALOG = ROOT / "catalog" / "catalog.json"
CANONICAL_COVERAGE = ROOT / "catalog" / "coverage_matrix.json"
CANONICAL_SCHEMA = ROOT / "schemas" / "catalog.schema.json"
CANONICAL_FINDINGS = ROOT / "catalog" / "findings.json"
SKILL_CATALOG = ROOT / "skills" / "smartup-api" / "assets" / "catalog.json"
SKILL_INDEX = ROOT / "skills" / "smartup-api" / "assets" / "operation_index.json"
SKILL_OPS_DIR = ROOT / "skills" / "smartup-api" / "assets" / "operations"
SKILL_MODULES_DIR = ROOT / "skills" / "smartup-api" / "references" / "modules"
PKG_DATA_DIR = ROOT / "src" / "smartup" / "_data"

sys.path.insert(0, str(ROOT / "src"))

from smartup.discovery import (  # noqa: E402
    build_operation_index,
    format_operation_contract,
    render_module_reference_markdown,
)
from smartup.models import CatalogDocument  # noqa: E402


def build_compact_catalog(full_data: dict[str, Any]) -> dict[str, Any]:
    """Extract progressive-disclosure operation index from canonical catalog."""
    compact_ops = []
    for op in full_data["operations"]:
        official_src = next(
            (
                s["url"]
                for s in op["evidence_sources"]
                if s["source_kind"] == "official-documentation"
            ),
            op["evidence_sources"][0]["url"],
        )
        compact_ops.append(
            {
                "id": op["id"],
                "module": op["module"],
                "path": op["path"],
                "method": op["http_method"],
                "api_version": op["api_version"],
                "risk": op["risk"],
                "verification_status": op["verification_status"],
                "official_verified": op["official_verified"],
                "live_verified": op["live_verified"],
                "approval_required": op["approval_required"],
                "sandbox_verified": op["sandbox_verified"],
                "readback_verified": op["readback_verified"],
                "enabled": op["enabled"],
                "primary_collection_key": op["response_schema"]["primary_collection_key"],
                "has_limits_object": op["response_schema"]["has_limits_object"],
                "source": official_src,
            }
        )
    return {
        "schema_version": 2,
        "base_url": full_data["base_url"],
        "official_docs_release": full_data["official_docs_release"],
        "inventory_complete": full_data["inventory_complete"],
        "canonical_catalog": "catalog/catalog.json",
        "operations": compact_ops,
    }


def _module_reference_pairs(catalog: CatalogDocument) -> list[tuple[Path, str]]:
    modules = sorted({op.module for op in catalog.operations})
    pairs: list[tuple[Path, str]] = []
    index_lines = [
        "# Module-Specific API Reference Indexes",
        "",
        "Generated from `catalog/catalog.json`. "
        "Each module summary lists endpoints without duplicating full field trees.",
        "",
        "| Module | Operations | Reads | Writes/Destructive | Reference |",
        "| --- | ---: | ---: | ---: | --- |",
    ]
    for mod in modules:
        mod_ops = [op for op in catalog.operations if op.module == mod]
        reads = sum(1 for o in mod_ops if o.risk.value == "read")
        writes = len(mod_ops) - reads
        pairs.append(
            (SKILL_MODULES_DIR / f"{mod}.md", render_module_reference_markdown(catalog, mod))
        )
        index_lines.append(
            f"| `{mod}` | {len(mod_ops)} | {reads} | {writes} | [{mod}.md]({mod}.md) |"
        )
    index_lines.append("")
    pairs.append((SKILL_MODULES_DIR / "README.md", "\n".join(index_lines)))
    return pairs


def _lazy_operation_pairs(
    catalog: CatalogDocument, coverage_data: dict[str, Any] | None
) -> list[tuple[Path, str]]:
    cov_by_id: dict[str, dict[str, Any]] = {}
    if coverage_data and isinstance(coverage_data.get("operations"), list):
        cov_by_id = {
            str(entry["operation_id"]): entry
            for entry in coverage_data["operations"]
            if isinstance(entry, dict) and "operation_id" in entry
        }
    pairs: list[tuple[Path, str]] = []
    for op in catalog.operations:
        detail = format_operation_contract(
            catalog, op.id, coverage_entry=cov_by_id.get(op.id)
        )
        pairs.append(
            (
                SKILL_OPS_DIR / f"{op.id}.json",
                json.dumps(detail, indent=2, ensure_ascii=False) + "\n",
            )
        )
    return pairs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail if skill catalog or packaged _data files are out of sync",
    )
    args = parser.parse_args()

    full_text = CANONICAL_CATALOG.read_text(encoding="utf-8")
    full_data = json.loads(full_text)
    catalog_doc = CatalogDocument.model_validate(full_data)
    coverage_data = (
        json.loads(CANONICAL_COVERAGE.read_text(encoding="utf-8"))
        if CANONICAL_COVERAGE.exists()
        else None
    )

    expected_compact = (
        json.dumps(build_compact_catalog(full_data), indent=2, ensure_ascii=False) + "\n"
    )
    expected_index = (
        json.dumps(build_operation_index(catalog_doc, coverage_data), indent=2, ensure_ascii=False)
        + "\n"
    )

    sync_pairs: list[tuple[Path, str]] = [
        (SKILL_CATALOG, expected_compact),
        (SKILL_INDEX, expected_index),
        (PKG_DATA_DIR / "catalog.json", full_text),
        (PKG_DATA_DIR / "catalog.schema.json", CANONICAL_SCHEMA.read_text(encoding="utf-8")),
        (PKG_DATA_DIR / "findings.json", CANONICAL_FINDINGS.read_text(encoding="utf-8")),
        *_module_reference_pairs(catalog_doc),
        *_lazy_operation_pairs(catalog_doc, coverage_data),
    ]

    if args.check:
        out_of_sync: list[str] = []
        for target, expected_content in sync_pairs:
            if not target.exists():
                out_of_sync.append(f"Missing synced asset: {target.relative_to(ROOT)}")
            elif target.read_text(encoding="utf-8") != expected_content:
                out_of_sync.append(f"Out of sync: {target.relative_to(ROOT)}")
        if out_of_sync:
            print("\n".join(out_of_sync), file=sys.stderr)
            return 1
        print(f"Skill catalog & package data in sync ({len(full_data['operations'])} operations).")
        return 0

    for target, expected_content in sync_pairs:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(expected_content, encoding="utf-8")
    print(f"Synchronized {len(full_data['operations'])} operations to skill assets and _data.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
