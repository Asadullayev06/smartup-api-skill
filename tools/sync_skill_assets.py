"""Synchronize or verify compact Skill assets from the canonical catalog."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CANONICAL_CATALOG = ROOT / "catalog" / "catalog.json"
SKILL_CATALOG = ROOT / "skills" / "smartup-api" / "assets" / "catalog.json"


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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if skill catalog is out of sync")
    args = parser.parse_args()

    full_data = json.loads(CANONICAL_CATALOG.read_text(encoding="utf-8"))
    expected = build_compact_catalog(full_data)
    rendered = json.dumps(expected, indent=2, ensure_ascii=False) + "\n"

    if args.check:
        if not SKILL_CATALOG.exists():
            print(f"Missing skill catalog: {SKILL_CATALOG}", file=sys.stderr)
            return 1
        actual = SKILL_CATALOG.read_text(encoding="utf-8")
        if actual != rendered:
            print("Skill catalog is out of sync with catalog/catalog.json", file=sys.stderr)
            return 1
        print(f"Skill catalog in sync ({len(expected['operations'])} operations).")
        return 0

    SKILL_CATALOG.parent.mkdir(parents=True, exist_ok=True)
    SKILL_CATALOG.write_text(rendered, encoding="utf-8")
    print(f"Synchronized {len(expected['operations'])} operations to {SKILL_CATALOG}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
