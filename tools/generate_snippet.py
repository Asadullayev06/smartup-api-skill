"""CLI wrapper for safe offline SmartUp integration code generation."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import cast

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from smartup.catalog import load_catalog  # noqa: E402
from smartup.codegen import (  # noqa: E402
    SUPPORTED_CATEGORIES,
    SUPPORTED_LANGUAGES,
    SUPPORTED_SHELLS,
    Language,
    ShellTarget,
    TemplateCategory,
    generate_code,
)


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
        "--category",
        "-c",
        choices=list(SUPPORTED_CATEGORIES),
        default="mock_executable",
        help="Template category (educational, mock_executable, future_authorized)",
    )
    parser.add_argument(
        "--shell",
        choices=list(SUPPORTED_SHELLS),
        default="bash",
        help="Shell target when generating cURL snippets",
    )
    parser.add_argument(
        "--catalog",
        type=Path,
        default=ROOT / "catalog" / "catalog.json",
        help="Canonical catalog JSON path",
    )
    args = parser.parse_args(argv)

    catalog = load_catalog(args.catalog)
    artifact = generate_code(
        catalog,
        args.operation_id,
        cast(Language, args.lang),
        category=cast(TemplateCategory, args.category),
        shell_target=cast(ShellTarget, args.shell),
    )
    print(artifact.code)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
