"""Tests for offline code generation across Python, JavaScript, TypeScript, and cURL."""

from __future__ import annotations

import json
import shutil
import subprocess
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from smartup.catalog import load_catalog
from smartup.codegen import SUPPORTED_LANGUAGES, generate_code

ROOT = Path(__file__).resolve().parents[2]


def _load_generated_module(code: str) -> dict[str, Any]:
    ns: dict[str, Any] = {}
    exec(compile(code, "<generated>", "exec"), ns, ns)  # noqa: S102
    return ns


def test_codegen_covers_all_four_languages_and_api_generations() -> None:
    catalog = load_catalog(ROOT / "catalog" / "catalog.json")
    for op_id in ("order_export", "v2_inventory_list", "price_type", "v2_order_v3_export"):
        for lang in SUPPORTED_LANGUAGES:
            art = generate_code(catalog, op_id, lang, unresolved_ambiguities=2)
            assert art.operation_id == op_id
            assert art.write_execution_disabled is False
            assert "https://app-api.smartup.online" in art.code
            assert "unresolved official documentation ambiguity" in art.code
            assert "filial_id" in art.code
            assert "project_code" in art.code
            # Never embed real secret values
            assert "SMARTUP_API_AUTH" not in art.code

    # Unsupported candidate must be rejected
    with pytest.raises(ValueError, match="unsupported"):
        generate_code(catalog, "staff_export", "python")


def test_generated_python_executes_against_mock_transport_with_all_guards() -> None:
    catalog = load_catalog(ROOT / "catalog" / "catalog.json")

    # 1. v2-list cursor pagination + project_code + Decimal + redaction
    inv_code = generate_code(catalog, "v2_inventory_list", "python").code
    ns = _load_generated_module(inv_code)

    seen_cursors: list[str] = []

    def handler_cursor(request: httpx.Request) -> httpx.Response:
        assert request.headers["project_code"] == "trade"
        assert request.headers["filial_id"] == "ORG_SYNTH_1"
        seen_cursors.append(request.headers["cursor"])
        if request.headers["cursor"] == "0":
            return httpx.Response(
                200,
                json={
                    "data": [{"product_id": "101", "price": "12500.33"}],
                    "meta": {"next_cursor": "101"},
                },
            )
        return httpx.Response(
            200,
            json={"data": [{"product_id": "102", "price": "50.00"}], "meta": {"next_cursor": "-1"}},
        )

    pages = ns["fetch_v2_inventory_list_pages"](
        filial_id="ORG_SYNTH_1",
        payload={},
        username="u",
        password="p",
        max_pages=5,
        transport=httpx.MockTransport(handler_cursor),
    )
    assert len(pages) == 2
    assert seen_cursors == ["0", "101"]
    assert ns["parse_decimal_field"]("12500.33") == Decimal("12500.33")
    assert ns["redact_sensitive"]("Basic dGVzdDpzZWNyZXQ=") == "Basic [REDACTED]"

    # 2. HTTP 200 error envelope detection
    err_transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, json={"error_code": "ERR_AUTH", "message": "Denied"})
    )
    with pytest.raises(RuntimeError, match="HTTP 200 error"):
        ns["fetch_v2_inventory_list_pages"](
            filial_id="ORG_SYNTH_1",
            payload={},
            transport=err_transport,
        )

    # 3. Redirect rejection (302)
    redir_transport = httpx.MockTransport(
        lambda _req: httpx.Response(302, headers={"Location": "https://evil.example"})
    )
    with pytest.raises(RuntimeError, match="redirect"):
        ns["fetch_v2_inventory_list_pages"](
            filial_id="ORG_SYNTH_1",
            payload={},
            transport=redir_transport,
        )

    # 4. Empty body rejected on 30-day window classic export (order_export)
    ord_ns = _load_generated_module(generate_code(catalog, "order_export", "python").code)
    with pytest.raises(ValueError, match="Empty body"):
        ord_ns["validate_read_request"]({})

    # 5. Quota exhaustion stops pagination cleanly on price_type (offset-limit)
    pt_ns = _load_generated_module(generate_code(catalog, "price_type", "python").code)
    pt_calls = 0

    def handler_quota(_req: httpx.Request) -> httpx.Response:
        nonlocal pt_calls
        pt_calls += 1
        return httpx.Response(
            200,
            json={
                "count": "20",
                "data": [{"price_type_id": "1", "code": "001"}],
                "limits": {"has_limit": "Y", "left_limit_quant": "0"},
            },
        )

    pt_pages = pt_ns["fetch_price_type_pages"](
        filial_id="ORG_SYNTH_1",
        payload={"limit": 1, "offset": 0},
        max_pages=5,
        transport=httpx.MockTransport(handler_quota),
    )
    assert pt_calls == 1
    assert len(pt_pages) == 1


def test_generated_write_templates_disable_execution_and_validate_locally() -> None:
    catalog = load_catalog(ROOT / "catalog" / "catalog.json")
    for op_id in ("order_import", "product_photo_import"):
        for lang in SUPPORTED_LANGUAGES:
            art = generate_code(catalog, op_id, lang)
            assert art.write_execution_disabled is True
            assert "disabled" in art.code.lower()

    py_art = generate_code(catalog, "product_photo_import", "python")
    ns = _load_generated_module(py_art.code)
    assert ns["WRITE_EXECUTION_ENABLED"] is False
    sample = json.loads(json.dumps([{"product_code": "P-01", "photo_sha": "abc"}]))
    # Validate real synthetic example from catalog works cleanly
    photo_op = next(o for o in catalog.operations if o.id == "product_photo_import")
    prepared = ns["prepare_product_photo_import"](photo_op.synthetic_request_example, "ORG_SYNTH_1")
    assert prepared["executed"] is False
    assert prepared["headers"]["Authorization"] == "[REDACTED]"
    assert sample[0]["product_code"] == "P-01"


def test_generated_javascript_syntax_check_if_node_available(tmp_path: Path) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node runtime not installed")
    catalog = load_catalog(ROOT / "catalog" / "catalog.json")
    for op_id in ("v2_inventory_list", "order_import"):
        js_code = generate_code(catalog, op_id, "javascript").code
        js_file = tmp_path / f"{op_id}.mjs"
        js_file.write_text(js_code, encoding="utf-8")
        proc = subprocess.run(  # noqa: S603
            [node, "--check", str(js_file)], capture_output=True, text=True, check=False
        )
        assert proc.returncode == 0, proc.stderr
