"""Validate SKILL.md frontmatter, local markdown links, and core docs presence."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
REQUIRED_DOCS = [
    ROOT / "README.md",
    ROOT / "CHANGELOG.md",
    ROOT / "CONTRIBUTING.md",
    ROOT / "SECURITY.md",
    ROOT / "ROADMAP.md",
    ROOT / "CODE_OF_CONDUCT.md",
    ROOT / "LICENSE",
    ROOT / "NOTICE",
    ROOT / "skills" / "smartup-api" / "SKILL.md",
    ROOT / "skills" / "smartup-api" / "references" / "quickstart.md",
    ROOT / "docs" / "en" / "architecture.md",
    ROOT / "docs" / "en" / "contract-discrepancies.md",
    ROOT / "docs" / "en" / "licensing-and-provenance.md",
    ROOT / "docs" / "en" / "migration-2026.md",
    ROOT / "docs" / "en" / "mcp-connector-analysis.md",
    ROOT / "docs" / "en" / "org-isolation-and-suspension.md",
    ROOT / "docs" / "en" / "phase02-verification-plan.md",
    ROOT / "docs" / "en" / "release-v0.3.0-alpha.md",
    ROOT / "docs" / "en" / "security-model.md",
    ROOT / "docs" / "en" / "verification-lifecycle.md",
    ROOT / "docs" / "en" / "user-guide" / "README.md",
    ROOT / "docs" / "en" / "user-guide" / "org-products-pricing.md",
    ROOT / "docs" / "en" / "user-guide" / "orders-warehouse-logistics.md",
    ROOT / "docs" / "en" / "user-guide" / "finance-mobile-errors.md",
    ROOT / "docs" / "en" / "recipes" / "README.md",
    ROOT / "docs" / "en" / "recipes" / "core-sync-recipes.md",
    ROOT / "docs" / "en" / "recipes" / "workflow-and-platform-recipes.md",
    ROOT / "docs" / "en" / "api-index.md",
    ROOT / "docs" / "en" / "platforms.md",
    ROOT / "docs" / "en" / "developer-quickstart.md",
    ROOT / "docs" / "en" / "sdk-quickstart.md",
    ROOT / "docs" / "en" / "sdk-reference.md",
    ROOT / "docs" / "en" / "evaluation-benchmark.md",
    ROOT / "docs" / "en" / "live-verification-architecture.md",
    ROOT / "docs" / "en" / "reference-apps.md",
    ROOT / "docs" / "en" / "request-contract-ledger.md",
    ROOT / "docs" / "ru" / "README.md",
    ROOT / "docs" / "uz" / "README.md",
    ROOT / "mkdocs.yml",
]
LINK_RE = re.compile(r"\[[^\]]+\]\(([^)#]+)(?:#[^)]+)?\)")


def validate_skill_frontmatter(skill_md: Path) -> list[str]:
    text = skill_md.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return ["SKILL.md missing YAML frontmatter start"]
    end = text.find("\n---\n", 4)
    if end == -1:
        return ["SKILL.md missing YAML frontmatter terminator"]
    meta = yaml.safe_load(text[4:end])
    errors: list[str] = []
    if not isinstance(meta, dict):
        return ["SKILL.md frontmatter must be a mapping"]
    if meta.get("name") != "smartup-api":
        errors.append("SKILL.md name must be 'smartup-api'")
    if not isinstance(meta.get("description"), str) or not meta["description"].strip():
        errors.append("SKILL.md description is required")
    body_lines = text[end + 5 :].splitlines()
    if len(body_lines) > 150:
        errors.append(
            f"SKILL.md body too long ({len(body_lines)} lines > 150) for progressive disclosure"
        )
    return errors


def validate_markdown_links() -> list[str]:
    errors: list[str] = []
    md_files = (
        list(ROOT.glob("*.md"))
        + list((ROOT / "docs").rglob("*.md"))
        + list((ROOT / "skills").rglob("*.md"))
    )
    for md in md_files:
        text = md.read_text(encoding="utf-8")
        for target in LINK_RE.findall(text):
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            resolved = (md.parent / target).resolve()
            if not resolved.exists():
                errors.append(f"broken relative link in {md.relative_to(ROOT)}: {target}")
    return errors


def main() -> int:
    errors: list[str] = []
    for req in REQUIRED_DOCS:
        if not req.exists():
            errors.append(f"missing required doc: {req.relative_to(ROOT)}")
    skill_md = ROOT / "skills" / "smartup-api" / "SKILL.md"
    if skill_md.exists():
        errors.extend(validate_skill_frontmatter(skill_md))
    errors.extend(validate_markdown_links())
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print("Documentation validation passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
