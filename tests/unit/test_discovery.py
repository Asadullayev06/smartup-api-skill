from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CANONICAL_CATALOG = ROOT / "catalog" / "catalog.json"


def _load_catalog() -> dict:
    return json.loads(CANONICAL_CATALOG.read_text(encoding="utf-8"))


def test_official_and_unsupported_counts() -> None:
    cat = _load_catalog()
    ops = cat["operations"]
    official = [op for op in ops if op["official_verified"]]
    unsupported = [op for op in ops if op["verification_status"] == "unsupported"]

    assert len(ops) == 98
    assert len(official) == 97
    assert len(unsupported) == 1
    assert sum(op["risk"] == "read" for op in official) == 54
    assert sum(op["risk"] == "write" for op in official) == 35
    assert sum(op["risk"] == "destructive" for op in official) == 8


def test_all_operations_disabled_in_phase01() -> None:
    cat = _load_catalog()
    assert cat["inventory_complete"] is False
    assert all(op["enabled"] is False and op["live_verified"] is False for op in cat["operations"])


def test_post_method_does_not_imply_write() -> None:
    cat = _load_catalog()
    official_reads = [
        op for op in cat["operations"] if op["official_verified"] and op["risk"] == "read"
    ]
    assert len(official_reads) == 54
    assert all(op["http_method"] == "POST" for op in official_reads)


def test_write_and_destructive_require_approval_metadata() -> None:
    cat = _load_catalog()
    mutations = [op for op in cat["operations"] if op["risk"] in ("write", "destructive")]
    assert len(mutations) == 43
    assert all(op["approval_required"] is True for op in mutations)


def test_price_type_official_envelope_corrected() -> None:
    cat = _load_catalog()
    price_type = next(op for op in cat["operations"] if op["id"] == "price_type")
    assert price_type["response_schema"]["primary_collection_key"] == "data"
    assert price_type["response_schema"]["has_limits_object"] is False

    product_price = next(op for op in cat["operations"] if op["id"] == "product_price")
    assert product_price["response_schema"]["primary_collection_key"] == "inventory"
