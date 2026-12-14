"""Cross-language F38, F40, F41, F46 tests for Python, JavaScript, TypeScript, and cURL."""

from __future__ import annotations

import json
import os
import shlex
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


def test_f38_template_categories_and_live_transport_boundaries() -> None:
    catalog = load_catalog(ROOT / "catalog" / "catalog.json")

    for op_id in ("order_export", "v2_inventory_list", "price_type", "v2_order_v3_export"):
        for lang in SUPPORTED_LANGUAGES:
            edu = generate_code(catalog, op_id, lang, category="educational")
            assert edu.template_category == "educational"
            assert edu.live_transport_blocked is True
            assert edu.write_execution_disabled is False
            assert "https://app-api.smartup.online" in edu.code
            assert "SMARTUP_API_AUTH" not in edu.code

            mock_art = generate_code(catalog, op_id, lang, category="mock_executable")
            assert mock_art.template_category == "mock_executable"
            assert mock_art.live_transport_blocked is True

            fut_art = generate_code(catalog, op_id, lang, category="future_authorized")
            assert fut_art.template_category == "future_authorized"
            assert fut_art.live_transport_blocked is False

    # F41: Auto-derived warnings from canonical catalog without manual ambiguity counts
    order_art = generate_code(catalog, "order_export", "python")
    assert any("enabled=False" in w for w in order_art.warnings)
    assert any("ambiguity note(s)" in w for w in order_art.warnings)

    # Mock executable Python MUST reject None and real httpx.HTTPTransport BEFORE network I/O
    ns = _load_generated_module(generate_code(catalog, "price_type", "python").code)
    with pytest.raises(PermissionError, match="MockTransport"):
        ns["fetch_price_type_pages"](filial_id="ORG_SYNTH_1", payload={"limit": 1, "offset": 0})
    with pytest.raises(PermissionError, match="MockTransport"):
        ns["fetch_price_type_pages"](
            filial_id="ORG_SYNTH_1",
            payload={"limit": 1, "offset": 0},
            transport=httpx.HTTPTransport(),
        )

    # Future-authorized rejects None authorization BEFORE transport
    fut_ns = _load_generated_module(
        generate_code(catalog, "price_type", "python", category="future_authorized").code
    )
    with pytest.raises(PermissionError, match="LiveAuthorizationBoundary"):
        fut_ns["fetch_price_type_pages"](filial_id="ORG_SYNTH_1", payload={"limit": 1, "offset": 0})

    # Unsupported candidate blocked
    with pytest.raises(ValueError, match="unsupported"):
        generate_code(catalog, "staff_export", "python")


def test_f41_generated_python_generations_validation_dates_quota_and_errors() -> None:
    catalog = load_catalog(ROOT / "catalog" / "catalog.json")

    # 1. v2-list cursor-headers + duplicate tracking + org isolation + Decimal/leading-zero
    inv_ns = _load_generated_module(generate_code(catalog, "v2_inventory_list", "python").code)
    assert inv_ns["parse_decimal_field"]("12500.33") == Decimal("12500.33")
    assert inv_ns["preserve_identifier"]("00042") == "00042"
    assert inv_ns["redact_sensitive"]("Basic dGVzdDpzZWNyZXQ=") == "Basic [REDACTED]"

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
            json={
                "data": [{"product_id": "101", "price": "12500.33"}],
                "meta": {"next_cursor": "-1"},
            },
        )

    res = inv_ns["fetch_v2_inventory_list_pages"](
        filial_id="ORG_SYNTH_1",
        payload={},
        max_pages=5,
        transport=httpx.MockTransport(handler_cursor),
    )
    assert seen_cursors == ["0", "101"]
    assert res["completed"] is True
    assert res["incomplete_reason"] is None
    assert res["total_rows"] == 2
    assert len(res["duplicate_row_keys"]) == 1

    # Cursor cycle triggers incomplete export cleanly
    cycle_res = inv_ns["fetch_v2_inventory_list_pages"](
        filial_id="ORG_SYNTH_1",
        payload={},
        max_pages=5,
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(200, json={"data": [], "meta": {"next_cursor": "0"}})
        ),
    )
    assert cycle_res["completed"] is False
    assert cycle_res["incomplete_reason"] == "cursor_cycle_detected"

    # Org scope violation rejected on branch-scoped endpoint
    ord_ns = _load_generated_module(generate_code(catalog, "v2_order_list", "python").code)
    with pytest.raises(PermissionError, match="Organization scope mismatch"):
        ord_ns["fetch_v2_order_list_pages"](
            filial_id="101",
            payload={},
            transport=httpx.MockTransport(
                lambda _r: httpx.Response(
                    200,
                    json={
                        "data": [{"filial_id": "999", "deal_id": "1"}],
                        "meta": {"next_cursor": "-1"},
                    },
                )
            ),
        )

    # Global reference endpoint (e.g. price_type) accepts company-global rows without branch error
    pt_ns = _load_generated_module(generate_code(catalog, "price_type", "python").code)
    pt_res = pt_ns["fetch_price_type_pages"](
        filial_id="101",
        payload={"limit": 1, "offset": 0},
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(
                200,
                json={
                    "count": "20",
                    "data": [{"price_type_id": "1", "code": "001"}],
                    "limits": {"has_limit": "Y", "left_limit_quant": "0"},
                },
            )
        ),
    )
    assert pt_res["completed"] is False
    assert pt_res["incomplete_reason"] == "quota_floor_reached"

    # Unknown quota state stops cleanly
    pt_unk = pt_ns["fetch_price_type_pages"](
        filial_id="101",
        payload={"limit": 1, "offset": 0},
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(
                200,
                json={
                    "count": "20",
                    "data": [],
                    "limits": {"has_limit": "Y", "left_limit_quant": ""},
                },
            )
        ),
    )
    assert pt_unk["completed"] is False
    assert pt_unk["incomplete_reason"] == "unknown_quota_state"

    # v3 page-number pagination & max_pages budget incomplete
    v3_ns = _load_generated_module(generate_code(catalog, "v2_order_v3_export", "python").code)
    v3_pages_seen: list[int] = []

    def handler_v3(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        v3_pages_seen.append(body["page_number"])
        if body["page_number"] == 1:
            return httpx.Response(
                200,
                json={
                    "order": [{"filial_id": "101", "deal_id": "1"}],
                    "metadata": {},
                    "limits": {},
                },
            )
        return httpx.Response(200, json={"order": [], "metadata": {}, "limits": {}})

    v3_res = v3_ns["fetch_v2_order_v3_export_pages"](
        filial_id="101",
        payload={"filial_code": "101"},
        max_pages=5,
        transport=httpx.MockTransport(handler_v3),
    )
    assert v3_pages_seen == [1, 2]
    assert v3_res["completed"] is True

    # Unknown field, missing vs empty payload, and page ceiling validation
    with pytest.raises(ValueError, match="Unsupported request field"):
        v3_ns["validate_read_request"]({"bogus_field": 1})
    with pytest.raises(ValueError, match="Request payload cannot be None"):
        v3_ns["validate_read_request"](None)

    classic_ns = _load_generated_module(generate_code(catalog, "order_export", "python").code)
    with pytest.raises(ValueError, match="Empty \\{\\} payload blocked"):
        classic_ns["validate_read_request"]({})

    with pytest.raises(ValueError, match="limit must be 1"):
        pt_ns["validate_read_request"]({"limit": 99999})
    with pytest.raises(ValueError, match="page_size must be 1"):
        inv_ns["fetch_v2_inventory_list_pages"](
            filial_id="101",
            payload={},
            page_size=99999,
            transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={})),
        )

    # Endpoint-specific date formats
    visit_ns = _load_generated_module(
        generate_code(catalog, "visit_aggregated_export", "python").code
    )
    visit_ns["validate_read_request"](
        {"filial_id": "101", "from": "14/12/2026", "to": "14/12/2026"}
    )
    with pytest.raises(ValueError, match="Invalid date format"):
        visit_ns["validate_read_request"](
            {"filial_id": "101", "from": "14.12.2026", "to": "14/12/2026"}
        )

    rec_ns = _load_generated_module(
        generate_code(catalog, "v2_reconciliation_act_export", "python").code
    )
    rec_ns["validate_read_request"](
        {
            "begin_date": "2026-12-01T00:00:00",
            "end_date": "2026-12-14T23:59:59",
            "person_code": "P1",
            "currency_code": "UZS",
        }
    )
    with pytest.raises(ValueError, match="Invalid date format"):
        rec_ns["validate_read_request"](
            {
                "begin_date": "01.12.2026",
                "end_date": "2026-12-14T23:59:59",
                "person_code": "P1",
                "currency_code": "UZS",
            }
        )

    # HTTP 200 app error, scalar envelope, 401/403, 429, 302 redirect
    with pytest.raises(RuntimeError, match="HTTP 200 application error"):
        inv_ns["fetch_v2_inventory_list_pages"](
            filial_id="101",
            payload={},
            transport=httpx.MockTransport(
                lambda _r: httpx.Response(200, json={"error_code": "E1", "message": "Denied"})
            ),
        )
    with pytest.raises(RuntimeError, match="HTTP 200 application error"):
        inv_ns["fetch_v2_inventory_list_pages"](
            filial_id="101",
            payload={},
            transport=httpx.MockTransport(lambda _r: httpx.Response(200, json="scalar")),
        )
    with pytest.raises(PermissionError, match="403"):
        inv_ns["fetch_v2_inventory_list_pages"](
            filial_id="101",
            payload={},
            transport=httpx.MockTransport(lambda _r: httpx.Response(403, json={})),
        )
    with pytest.raises(RuntimeError, match="redirect"):
        inv_ns["fetch_v2_inventory_list_pages"](
            filial_id="101",
            payload={},
            transport=httpx.MockTransport(
                lambda _r: httpx.Response(302, headers={"Location": "https://evil.example"})
            ),
        )
    rl_res = inv_ns["fetch_v2_inventory_list_pages"](
        filial_id="101",
        payload={},
        transport=httpx.MockTransport(lambda _r: httpx.Response(429, json={})),
    )
    assert rl_res["completed"] is False
    assert rl_res["incomplete_reason"] == "rate_limited_429"


def test_f40_f48_curl_shell_safe_execution_and_boundaries(tmp_path: Path) -> None:
    catalog = load_catalog(ROOT / "catalog" / "catalog.json")
    special_payload = {
        "note": "O'zbek $export price\\path\nline2 — Маҳсулот",
        "limit": 1,
        "offset": 0,
    }
    bash_art = generate_code(
        catalog,
        "price_type",
        "curl",
        category="mock_executable",
        shell_target="bash",
        payload_override=special_payload,
    )
    assert bash_art.shell_target == "bash"
    cmd_lines = [
        ln for ln in bash_art.code.splitlines() if ln.strip() and not ln.lstrip().startswith("#")
    ]
    joined = " ".join(ln.rstrip("\\").strip() for ln in cmd_lines)
    assert "-u " not in joined
    assert "--config" not in joined
    assert "--max-redirs 0" in joined
    assert "app-api.smartup.online" not in joined
    assert "'http://127.0.0.1:18080/b/anor/api/v2/mkr/price_type$export'" in bash_art.code

    # Verify literal URL preservation via shlex parsing
    tokens = shlex.split(joined)
    assert tokens[-1] == "http://127.0.0.1:18080/b/anor/api/v2/mkr/price_type$export"
    assert "-q" in tokens
    assert "-k" not in tokens and "--insecure" not in tokens and "-L" not in tokens

    # Execute actual Bash against a mocked `curl` script capturing exact argv bytes (POSIX)
    if os.name == "posix" and Path("/bin/bash").exists():
        mock_curl = tmp_path / "curl"
        captured_args_file = tmp_path / "captured.json"
        mock_curl.write_text(
            "#!/usr/bin/env python3\n"
            "import json, sys, pathlib\n"
            f"out = pathlib.Path({str(captured_args_file)!r})\n"
            "out.write_text(json.dumps(sys.argv[1:], ensure_ascii=False), encoding='utf-8')\n",
            encoding="utf-8",
        )
        mock_curl.chmod(0o755)
        env = {**os.environ, "PATH": f"{tmp_path}:{os.environ.get('PATH', '')}"}

        script_file = tmp_path / "run.sh"
        script_file.write_text(bash_art.code, encoding="utf-8")
        proc = subprocess.run(  # noqa: S603
            ["/bin/bash", str(script_file)], env=env, capture_output=True, text=True, check=False
        )
        assert proc.returncode == 0, proc.stderr
        captured = json.loads(captured_args_file.read_text(encoding="utf-8"))
        assert captured[-1] == "http://127.0.0.1:18080/b/anor/api/v2/mkr/price_type$export"
        raw_idx = captured.index("--data-raw") + 1
        assert json.loads(captured[raw_idx]) == special_payload

        # F48: educational and future_authorized cURL templates MUST NEVER invoke curl
        for non_exec_cat, exp_rc in (("educational", 0), ("future_authorized", 1)):
            captured_args_file.unlink(missing_ok=True)
            art = generate_code(
                catalog, "price_type", "curl", category=non_exec_cat, shell_target="bash"
            )
            non_comment = "\n".join(
                ln for ln in art.code.splitlines() if ln.strip() and not ln.lstrip().startswith("#")
            )
            assert "--config" not in non_comment
            assert "curl " not in non_comment
            sfile = tmp_path / f"{non_exec_cat}.sh"
            sfile.write_text(art.code, encoding="utf-8")
            run_p = subprocess.run(  # noqa: S603
                ["/bin/bash", str(sfile)], env=env, capture_output=True, text=True, check=False
            )
            assert run_p.returncode == exp_rc
            assert not captured_args_file.exists()

    # PowerShell target preserves literal $export & enforces F48 boundaries
    ps_art = generate_code(
        catalog,
        "price_type",
        "curl",
        category="mock_executable",
        shell_target="powershell",
        payload_override=special_payload,
    )
    assert ps_art.shell_target == "powershell"
    ps_non_comment = "\n".join(
        ln for ln in ps_art.code.splitlines() if ln.strip() and not ln.lstrip().startswith("#")
    )
    assert "'http://127.0.0.1:18080/b/anor/api/v2/mkr/price_type$export'" in ps_art.code
    assert "app-api.smartup.online" not in ps_non_comment
    assert "--config" not in ps_non_comment
    assert "$payload = @'" in ps_art.code

    ps_fut = generate_code(
        catalog, "price_type", "curl", category="future_authorized", shell_target="powershell"
    )
    assert "curl.exe" not in ps_fut.code
    assert "throw " in ps_fut.code


def test_generated_write_templates_disable_execution_and_validate_locally() -> None:
    catalog = load_catalog(ROOT / "catalog" / "catalog.json")
    for op_id in ("order_import", "product_photo_import"):
        for lang in SUPPORTED_LANGUAGES:
            art = generate_code(catalog, op_id, lang)
            assert art.write_execution_disabled is True
            assert "disabled" in art.code.lower()

    ns = _load_generated_module(generate_code(catalog, "product_photo_import", "python").code)
    assert ns["WRITE_EXECUTION_ENABLED"] is False
    photo_op = next(o for o in catalog.operations if o.id == "product_photo_import")
    prepared = ns["prepare_product_photo_import"](photo_op.synthetic_request_example, "ORG_SYNTH_1")
    assert prepared["executed"] is False
    assert prepared["headers"]["Authorization"] == "[REDACTED]"


def test_f46_javascript_and_typescript_node_runtime_execution(tmp_path: Path) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node runtime not installed")

    catalog = load_catalog(ROOT / "catalog" / "catalog.json")
    for op_id, lang, ext in (
        ("v2_inventory_list", "javascript", "mjs"),
        ("price_type", "javascript", "mjs"),
        ("v2_order_v3_export", "javascript", "mjs"),
        ("order_import", "javascript", "mjs"),
        ("v2_inventory_list", "typescript", "ts"),
        ("price_type", "typescript", "ts"),
        ("v2_order_v3_export", "typescript", "ts"),
        ("order_import", "typescript", "ts"),
    ):
        art = generate_code(catalog, op_id, lang)  # type: ignore[arg-type]
        assert 'const BASE_URL = "https://mock.smartup.invalid";' in art.code
        assert 'const BASE_URL = "https://app-api.smartup.online";' not in art.code
        out_file = tmp_path / f"{op_id}.{ext}"
        out_file.write_text(art.code, encoding="utf-8")
        if ext == "mjs":
            chk = subprocess.run(  # noqa: S603
                [node, "--check", str(out_file)], capture_output=True, text=True, check=False
            )
            assert chk.returncode == 0, chk.stderr

    # Also test future_authorized JS template refuses live calls even with authorization
    fut_js = generate_code(
        catalog, "v2_inventory_list", "javascript", category="future_authorized"
    )
    (tmp_path / "v2_inventory_list_fut.mjs").write_text(fut_js.code, encoding="utf-8")

    # Execute actual JS AND TS harness in Node 22 (--experimental-strip-types handles .ts)
    harness = tmp_path / "runner.mjs"
    harness.write_text(
        """
import assert from "node:assert/strict";
import {
  createMockTransport,
  fetchV2InventoryList,
  parseNumericStringPreservingDigits,
} from "./v2_inventory_list.mjs";
import { createMockTransport as createPtMock, fetchPriceType } from "./price_type.mjs";
import {
  createMockTransport as createV3Mock,
  fetchV2OrderV3Export,
  redactSecretHeader,
} from "./v2_order_v3_export.mjs";
import { prepareOrderImport } from "./order_import.mjs";
import {
  createMockTransport as createTsMock,
  fetchV2InventoryList as fetchV2InventoryListTs,
} from "./v2_inventory_list.ts";
import {
  createMockTransport as createFutMock,
  fetchV2InventoryList as fetchFutInv,
} from "./v2_inventory_list_fut.mjs";

// 1. Missing fetchImpl, native globalThis.fetch, and unmarked callable rejected (F51)
await assert.rejects(
  () => fetchV2InventoryList({ filialId: "101", payload: {} }),
  /createMockTransport|disabled/i
);
await assert.rejects(
  () => fetchV2InventoryList({ filialId: "101", payload: {}, fetchImpl: globalThis.fetch }),
  /Native globalThis\\.fetch is rejected/
);
await assert.rejects(
  () =>
    fetchV2InventoryListTs({ filialId: "101", payload: {}, fetchImpl: globalThis.fetch }),
  /Native globalThis\\.fetch is rejected/
);
assert.throws(
  () => createMockTransport(globalThis.fetch),
  /Native globalThis\\.fetch cannot be wrapped/
);
await assert.rejects(
  () =>
    fetchV2InventoryList({
      filialId: "101",
      payload: {},
      fetchImpl: async () => new Response("{}", { status: 200 }),
    }),
  /Mock transport contract required/
);

// Future-authorized refuses execution in v0.4.0-alpha even with mock + authorization
await assert.rejects(
  () =>
    fetchFutInv({
      filialId: "101",
      payload: {},
      authorization: { issued: true },
      fetchImpl: createFutMock(async () => new Response("{}")),
    }),
  /disabled in v0\\.4\\.0-alpha/
);

// 2. Numeric float lossy check & leading zero preservation
assert.equal(parseNumericStringPreservingDigits("0042.50"), "0042.50");
assert.throws(() => parseNumericStringPreservingDigits(42.5), /IEEE-754/);
assert.equal(redactSecretHeader("Basic YWJj"), "Basic [REDACTED]");

// 3. Cursor pagination + synthetic destination URL check + TS parity
const mockHandler = async (url, init) => {
  assert.ok(url.startsWith("https://mock.smartup.invalid/"));
  const cur = init.headers.cursor;
  if (cur === "0") {
    return new Response(
      JSON.stringify({ data: [{ id: "1" }], meta: { next_cursor: "1" } }),
      { status: 200 }
    );
  }
  return new Response(
    JSON.stringify({ data: [{ id: "2" }], meta: { next_cursor: "-1" } }),
    { status: 200 }
  );
};
const jsInv = await fetchV2InventoryList({
  filialId: "101",
  payload: {},
  fetchImpl: createMockTransport(mockHandler),
});
assert.equal(jsInv.completed, true);
assert.equal(jsInv.rows.length, 2);
const tsInv = await fetchV2InventoryListTs({
  filialId: "101",
  payload: {},
  fetchImpl: createTsMock(mockHandler),
});
assert.equal(tsInv.completed, true);
assert.equal(tsInv.rows.length, 2);

// 4. Offset-limit + quota floor stop
const ptRes = await fetchPriceType({
  filialId: "101",
  payload: { limit: 10, offset: 0 },
  fetchImpl: createPtMock(
    async () =>
      new Response(
        JSON.stringify({
          count: "10",
          data: [{ code: "001" }],
          limits: { has_limit: "Y", left_limit_quant: "0" },
        }),
        { status: 200 }
      )
  ),
});
assert.equal(ptRes.completed, false);
assert.equal(ptRes.incompleteReason, "quota_floor_reached");

// 5. v3 page-number pagination
let pCount = 0;
const v3Res = await fetchV2OrderV3Export({
  filialId: "101",
  payload: { filial_code: "101" },
  fetchImpl: createV3Mock(async (_u, init) => {
    pCount += 1;
    const b = JSON.parse(init.body);
    return new Response(
      JSON.stringify({
        order: b.page_number === 1 ? [{ filial_id: "101", deal_id: "1" }] : [],
        metadata: {},
        limits: {},
      }),
      { status: 200 }
    );
  }),
});
assert.equal(pCount, 2);
assert.equal(v3Res.completed, true);

// 6. HTTP 200 error, 302 redirect, 429 rate-limit, org mismatch
await assert.rejects(
  () =>
    fetchV2InventoryList({
      filialId: "101",
      payload: {},
      fetchImpl: createMockTransport(
        async () =>
          new Response(JSON.stringify({ error_code: "99", message: "bad" }), { status: 200 })
      ),
    }),
  /HTTP 200 application error/
);
await assert.rejects(
  () =>
    fetchV2InventoryList({
      filialId: "101",
      payload: {},
      fetchImpl: createMockTransport(async () => ({ status: 302, ok: false })),
    }),
  /redirect/
);
const rlJs = await fetchV2InventoryList({
  filialId: "101",
  payload: {},
  fetchImpl: createMockTransport(async () => new Response("{}", { status: 429 })),
});
assert.equal(rlJs.completed, false);
assert.equal(rlJs.incompleteReason, "rate_limited_429");

await assert.rejects(
  () =>
    fetchV2OrderV3Export({
      filialId: "101",
      payload: { filial_code: "101" },
      fetchImpl: createV3Mock(
        async () =>
          new Response(
            JSON.stringify({
              order: [{ filial_id: "999", deal_id: "X" }],
              metadata: {},
              limits: {},
            }),
            { status: 200 }
          )
      ),
    }),
  /Organization scope mismatch/
);

// 7. Write helper stays disabled
const writePrep = prepareOrderImport({ filialId: "101", payload: { order: {} } });
assert.equal(writePrep.executed, false);
console.log("JS_AND_TS_MOCK_RUNTIME_OK");
""",
        encoding="utf-8",
    )
    proc = subprocess.run(  # noqa: S603
        [node, "--experimental-strip-types", str(harness)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
    assert "JS_AND_TS_MOCK_RUNTIME_OK" in proc.stdout


def test_f46_typescript_strict_tsc_if_available(tmp_path: Path) -> None:
    tsc = shutil.which("tsc")
    if not tsc:
        pytest.skip("tsc compiler not installed locally (enforced strictly in CI)")

    catalog = load_catalog(ROOT / "catalog" / "catalog.json")
    for op_id in ("v2_inventory_list", "price_type", "v2_order_v3_export", "order_import"):
        ts_file = tmp_path / f"{op_id}.ts"
        ts_file.write_text(generate_code(catalog, op_id, "typescript").code, encoding="utf-8")

    proc = subprocess.run(  # noqa: S603
        [
            tsc,
            "--noEmit",
            "--strict",
            "--target",
            "ES2022",
            "--module",
            "ES2022",
            "--moduleResolution",
            "bundler",
            str(tmp_path / "v2_inventory_list.ts"),
            str(tmp_path / "price_type.ts"),
            str(tmp_path / "v2_order_v3_export.ts"),
            str(tmp_path / "order_import.ts"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
