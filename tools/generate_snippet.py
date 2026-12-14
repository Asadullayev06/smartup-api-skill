"""CLI wrapper for safe offline SmartUp integration code generation."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import cast

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from smartup.catalog import load_catalog  # noqa: E402
from smartup.codegen import SUPPORTED_LANGUAGES, Language, generate_code  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation_id", help="Canonical catalog operation ID")
    parser.add_argument(
        "--lang",
        "-l",
        choices=list(SUPPORTED_LANGUAGES),
        default="python",
        help="Target output language",
    )
    parser.add_argument(
        "--catalog",
        type=Path,
        default=ROOT / "catalog" / "catalog.json",
        help="Canonical catalog JSON path",
    )
    args = parser.parse_args(argv)

    catalog = load_catalog(args.catalog)
    cov_path = args.catalog.parent / "coverage_matrix.json"
    amb = 0
    if cov_path.exists():
        cov = json.loads(cov_path.read_text(encoding="utf-8"))
        for row in cov.get("operations", []):
            if row.get("operation_id") == args.operation_id:
                amb = int(row.get("unresolved_ambiguities_count", 0))
                break

    artifact = generate_code(
        catalog,
        args.operation_id,
        cast(Language, args.lang),
        unresolved_ambiguities=amb,
    )
    print(artifact.code)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
