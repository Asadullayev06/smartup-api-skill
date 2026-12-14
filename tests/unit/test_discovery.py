"""Tests for offline multilingual API discovery and standalone skill search_api.py."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

from smartup.catalog import load_catalog
from smartup.discovery import (
    find_related_operations,
    format_operation_contract,
    search_operations,
)

ROOT = Path(__file__).resolve().parents[2]
SKILL_DIR = ROOT / "skills" / "smartup-api"


def test_multilingual_en_ru_uz_discovery_matches_relevant_operations() -> None:
    catalog = load_catalog(ROOT / "catalog" / "catalog.json")

    # English
    en_hits = search_operations(catalog, query="stock balance", risk="read")
    en_ids = [h.operation.id for h in en_hits]
    assert any(
        i in en_ids
        for i in ("balance", "inventory_balance_export_by_currency", "v2_inventory_balance_export")
    )

    # Russian Cyrillic
    ru_hits = search_operations(catalog, query="остаток склад", risk="read")
    ru_ids = [h.operation.id for h in ru_hits]
    assert any(i in ru_ids for i in ("balance", "v2_inventory_balance_export", "warehouses_export"))

    # Uzbek
    uz_hits = search_operations(catalog, query="qoldiq ombor buyurtma", risk="read")
    uz_ids = [h.operation.id for h in uz_hits]
    assert any(
        i in uz_ids for i in ("balance", "warehouses_export", "order_export", "v2_order_list")
    )

    # Uzbek price search
    uz_price = search_operations(catalog, query="narx", risk="read")
    assert any(h.operation.id in ("product_price", "price_type") for h in uz_price)


def test_discovery_filters_and_related_and_contract_detail() -> None:
    catalog = load_catalog(ROOT / "catalog" / "catalog.json")

    v2_lists = search_operations(catalog, api_version="v2-list")
    assert len(v2_lists) == 8
    assert all(h.operation.risk.value == "read" for h in v2_lists)

    related = find_related_operations(catalog, "order_export")
    related_ids = [r.id for r in related]
    assert "order_import" in related_ids

    detail = format_operation_contract(catalog, "price_type")
    assert detail["path"] == "/b/anor/api/v2/mkr/price_type$export"
    assert detail["enabled"] is False
    assert "project_code" in detail["required_headers"]
    assert "limit" in detail["optional_parameters"]


def test_standalone_search_api_script_runs_without_repo(tmp_path: Path) -> None:
    copied_skill = tmp_path / "portable_skill"
    shutil.copytree(SKILL_DIR, copied_skill)

    proc_search = subprocess.run(  # noqa: S603
        [
            sys.executable,
            str(copied_skill / "scripts" / "search_api.py"),
            "--query",
            "заказ",
            "--risk",
            "read",
            "--json",
        ],
        cwd=tmp_path,
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_search.returncode == 0, proc_search.stdout + proc_search.stderr
    payload = json.loads(proc_search.stdout)
    assert any(item["id"] in ("order_export", "v2_order_list") for item in payload)

    proc_show = subprocess.run(  # noqa: S603
        [
            sys.executable,
            str(copied_skill / "scripts" / "search_api.py"),
            "--show",
            "v2_inventory_list",
            "--json",
        ],
        cwd=tmp_path,
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_show.returncode == 0, proc_show.stdout + proc_show.stderr
    detail = json.loads(proc_show.stdout)
    assert detail["id"] == "v2_inventory_list"
    assert detail["pagination"]["mode"] == "cursor-headers"
    assert detail["enabled"] is False
    assert (copied_skill / "assets" / "operations" / "v2_inventory_list.json").exists()
    (copied_skill / "assets" / "catalog.json").unlink(missing_ok=True)

    # F45: --show order_import must lazily expose nested order.order_products.* fields
    proc_order = subprocess.run(  # noqa: S603
        [
            sys.executable,
            str(copied_skill / "scripts" / "search_api.py"),
            "--show",
            "order_import",
            "--json",
        ],
        cwd=tmp_path,
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_order.returncode == 0, proc_order.stdout + proc_order.stderr
    order_detail = json.loads(proc_order.stdout)
    req_paths = {f["path"]: f for f in order_detail["request_fields"]}
    assert "order.order_products" in req_paths
    assert "order.order_products.product_code" in req_paths
    assert req_paths["order.order_products.product_code"]["presence"] == "required"
    assert "provenance" in req_paths["order.order_products.product_code"]
    assert "documented_wire_type" in req_paths["order.deal_id"]
    assert "evidence_limitations" in order_detail
    assert "unresolved_ambiguities" in order_detail
    assert "verification_status" in order_detail

    # F45 parity: standalone --show matches smartup.discovery.format_operation_contract
    lib_detail = format_operation_contract(
        load_catalog(ROOT / "catalog" / "catalog.json"), "order_import"
    )
    assert len(order_detail["request_fields"]) == len(lib_detail["request_fields"])
    assert len(order_detail["response_fields"]) == len(lib_detail["response_fields"])
    assert {f["path"] for f in order_detail["request_fields"]} == {
        f["path"] for f in lib_detail["request_fields"]
    }

    # Verify --query relies solely on operation_index.json even without operations/*.json
    shutil.rmtree(copied_skill / "assets" / "operations")
    (copied_skill / "assets" / "catalog.json").unlink(missing_ok=True)
    proc_index_only = subprocess.run(  # noqa: S603
        [
            sys.executable,
            str(copied_skill / "scripts" / "search_api.py"),
            "--query",
            "product price",
            "--json",
        ],
        cwd=tmp_path,
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_index_only.returncode == 0, proc_index_only.stdout + proc_index_only.stderr
    assert any(item["id"] == "product_price" for item in json.loads(proc_index_only.stdout))

