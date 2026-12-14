"""Contract verification tests for all 14 integration recipe guides."""

from __future__ import annotations

import re
from pathlib import Path

from smartup.catalog import load_catalog

ROOT = Path(__file__).resolve().parents[2]
RECIPES_DIR = ROOT / "docs" / "en" / "recipes"

EXPECTED_RECIPES = [
    "Recipe 1: Full Product Synchronization",
    "Recipe 2: Incremental Product Synchronization",
    "Recipe 3: Price Monitoring",
    "Recipe 4: Stock Balance Synchronization",
    "Recipe 5: Sales Export Synchronization",
    "Recipe 6: Customer Master-Data Synchronization",
    "Recipe 7: Financial Reporting",
    "Recipe 8: Order Preparation",
    "Recipe 9: Multi-Branch Reporting",
    "Recipe 10: Excel Export Pipeline",
    "Recipe 11: PostgreSQL Integration",
    "Recipe 12: ERP and CRM Integration",
    "Recipe 13: API Host Migration",
    "Recipe 14: Error Recovery & Reconciliation",
]

REQUIRED_BULLET_FIELDS = [
    "Operation IDs:",
    "Data Dependencies:",
    "Required Permissions:",
    "Contracts & Headers:",
    "Pagination & Sync:",
    "Storage Design:",
    "External Identifiers & Dedup:",
    "Error Handling:",
    "Verification Limitations:",
    "Automated Testing:",
]


def test_all_14_recipes_exist_and_follow_template_and_catalog_ids() -> None:
    catalog = load_catalog(ROOT / "catalog" / "catalog.json")
    valid_ids = {op.id for op in catalog.operations}

    readme = (RECIPES_DIR / "README.md").read_text(encoding="utf-8")
    core = (RECIPES_DIR / "core-sync-recipes.md").read_text(encoding="utf-8")
    workflow = (RECIPES_DIR / "workflow-and-platform-recipes.md").read_text(encoding="utf-8")
    combined = core + "\n" + workflow

    assert "Documented Design" in readme
    assert "ORG-INC-FD98750B16B3" in readme
    assert "Write execution and live SmartUp requests remain **disabled**" in workflow

    for title in EXPECTED_RECIPES:
        assert title in combined, f"Missing recipe heading: {title}"

    # Verify every bullet recipe block includes all required architectural sections
    sections = re.split(r"^## Recipe \d+:", combined, flags=re.MULTILINE)[1:]
    assert len(sections) == 14
    for idx, body in enumerate(sections, start=1):
        for req in REQUIRED_BULLET_FIELDS:
            assert req in body, f"Recipe {idx} missing section '{req}'"

        # Verify Operation IDs belong to the canonical catalog.
        for line in body.splitlines():
            if "Operation IDs:" in line:
                tokens = re.findall(r"`([a-z][a-z0-9_]+)`", line)
                for tok in tokens:
                    if tok in ("app-api",):
                        continue
                    assert tok in valid_ids, f"Recipe {idx} cites unknown catalog ID '{tok}'"
