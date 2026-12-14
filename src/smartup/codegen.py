"""Safe offline code generation toolkit for documented SmartUp API operations.

Supports Python, JavaScript, TypeScript, and cURL templates grounded in
CatalogDocument contracts. Write operations emit validation and preparation
templates only with network execution strictly disabled.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Literal

from smartup.models import CatalogDocument, OperationRisk, OperationSpec
from smartup.read_verifier import resolve_project_code
from smartup.security import DEFAULT_BASE_URL

Language = Literal["python", "javascript", "typescript", "curl"]
SUPPORTED_LANGUAGES: tuple[Language, ...] = ("python", "javascript", "typescript", "curl")


@dataclass(frozen=True)
class GeneratedCodeArtifact:
    """Rendered integration code snippet plus explicit verification warnings."""

    operation_id: str
    language: Language
    risk: str
    api_version: str
    pagination_mode: str
    write_execution_disabled: bool
    warnings: tuple[str, ...]
    code: str


def _safe_identifier(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_]", "_", name)
    if not cleaned or cleaned[0].isdigit():
        return f"op_{cleaned}"
    return cleaned


def _camel_case(name: str) -> str:
    parts = [p for p in re.split(r"[^a-zA-Z0-9]+", name) if p]
    if not parts:
        return "callOperation"
    return parts[0].lower() + "".join(p.capitalize() for p in parts[1:])


def _sanitized_sample_payload(op: OperationSpec) -> Any:
    """Return a clean bounded payload placeholder without real identifiers or secrets."""
    if op.synthetic_request_example is None:
        return {}
    if isinstance(op.synthetic_request_example, list):
        return op.synthetic_request_example[:1]
    payload = dict(op.synthetic_request_example)
    # Keep bounded defaults explicit on generated read templates.
    if op.pagination.mode == "offset-limit":
        payload.setdefault("limit", 10)
        payload.setdefault("offset", 0)
    elif op.pagination.mode == "page-number":
        payload.setdefault("page_number", 1)
    return payload


def _build_warnings(op: OperationSpec, unresolved_ambiguities: int = 0) -> tuple[str, ...]:
    warnings: list[str] = [
        f"Catalog status: {op.verification_status.value} "
        f"(enabled={op.enabled}, live_verified={op.live_verified}).",
        f"Assumptions/limitations: {op.limitations}",
    ]
    if unresolved_ambiguities > 0:
        warnings.append(
            f"Has {unresolved_ambiguities} unresolved official documentation ambiguity note(s); "
            "verify payload fields in target tenant before production use."
        )
    if op.pagination.mode == "default-30-day-window":
        warnings.append(
            "Endpoint may silently default to a 30-day window without explicit date bounds."
        )
    if op.date_time_formats:
        warnings.append(f"Documented date/time format(s): {op.date_time_formats}.")
    if op.risk != OperationRisk.READ:
        warnings.append(
            "WRITE/DESTRUCTIVE OPERATION: template performs local validation/preparation ONLY; "
            "network execution is disabled."
        )
    return tuple(warnings)


def _render_python(
    op: OperationSpec,
    *,
    project_code: str,
    sample_payload_json: str,
    warnings: tuple[str, ...],
) -> str:
    fn_name = _safe_identifier(op.id)
    req_fields = op.required_parameters
    collection_key = op.response_schema.primary_collection_key or "data"
    is_write = op.risk != OperationRisk.READ
    warning_block = "\n".join(f"# - {w}" for w in warnings)

    if is_write:
        return f'''"""Prepared validation/dry-run template for SmartUp `{op.id}` ({op.risk.value}).

{warning_block}
"""

from __future__ import annotations

import json
from typing import Any

from smartup.catalog import load_catalog
from smartup.contracts import validate_request_contract
from smartup.security import canonical_payload_hash, validate_api_url

BASE_URL = "{DEFAULT_BASE_URL}"
ENDPOINT_PATH = "{op.path}"
PROJECT_CODE = "{project_code}"
WRITE_EXECUTION_ENABLED = False  # Must stay disabled without trusted approval authority.


def prepare_{fn_name}(payload: dict[str, Any] | list[Any], filial_id: str) -> dict[str, Any]:
    """Validate and prepare `{op.id}` locally without sending a network mutation."""
    target_url = validate_api_url(f"{{BASE_URL}}{{ENDPOINT_PATH}}")
    if not filial_id.strip():
        raise ValueError("filial_id header is required for organization binding")

    catalog = load_catalog()
    op = next(item for item in catalog.operations if item.id == "{op.id}")
    errors = validate_request_contract(op, payload)
    if errors:
        raise ValueError(f"Request contract validation failed: {{errors}}")

    digest = canonical_payload_hash(payload)
    if not WRITE_EXECUTION_ENABLED:
        return {{
            "executed": False,
            "reason": "Write execution is disabled in offline/alpha mode.",
            "operation_id": op.id,
            "target_url": target_url,
            "headers": {{
                "Content-Type": "application/json",
                "filial_id": filial_id,
                "project_code": PROJECT_CODE,
                "Authorization": "[REDACTED]",
            }},
            "payload_hash": digest,
        }}
    raise RuntimeError("Direct network write execution is disabled; use approval workflow.")


if __name__ == "__main__":
    sample = json.loads({json.dumps(sample_payload_json)})
    print(json.dumps(prepare_{fn_name}(sample, "<YOUR_FILIAL_ID>"), indent=2))
'''

    # Read operation template with MockTransport-compatible httpx client, TLS/redirect guards,
    # Decimal handling, HTTP 200 error envelope checks, pagination, and quota stop checks.
    pagination_mode = op.pagination.mode
    return f'''"""Generated bounded read client for SmartUp `{op.id}` ({op.api_version.value}).

{warning_block}
"""

from __future__ import annotations

import json
import os
import re
from decimal import Decimal
from typing import Any

import httpx

BASE_URL = "{DEFAULT_BASE_URL}"
ENDPOINT_PATH = "{op.path}"
PROJECT_CODE = "{project_code}"
REQUIRED_FIELDS = {req_fields!r}
PAGINATION_MODE = "{pagination_mode}"
PRIMARY_COLLECTION_KEY = "{collection_key}"
_AUTH_SECRET_RE = re.compile(r"(?i)(basic|bearer)\\s+[A-Za-z0-9+/=._-]+")


def redact_sensitive(text: str) -> str:
    """Redact credential tokens before logging diagnostics."""
    return _AUTH_SECRET_RE.sub(r"\\1 [REDACTED]", text)


def parse_decimal_field(value: Any) -> Decimal | None:
    """Parse financial amounts and counters safely without binary float drift."""
    if value in (None, ""):
        return None
    if isinstance(value, bool):
        raise ValueError("Boolean is not valid for numeric/Decimal field")
    return Decimal(str(value).strip())


def validate_read_request(payload: Any) -> None:
    """Fail closed on empty unbounded exports or missing required fields."""
    if not isinstance(payload, dict):
        raise ValueError("Read request payload must be a JSON object")
    if PAGINATION_MODE == "default-30-day-window" and not payload:
        raise ValueError("Empty body {{}} forbidden; pass explicit bounded date filters")
    for field_name in REQUIRED_FIELDS:
        if field_name not in payload or payload[field_name] in (None, ""):
            raise ValueError(f"Missing required parameter: {{field_name}}")


def _extract_app_error(body: Any) -> str | None:
    if not isinstance(body, dict):
        return "Response JSON root must be an object"
    if body.get("error") not in (None, "", False):
        return "application_error_field_present"
    if body.get("error_code") not in (None, "", 0, "0"):
        return f"app_error_code_{{body.get('error_code')}}"
    errs = body.get("errors")
    if isinstance(errs, list) and errs:
        return "application_errors_array_non_empty"
    return None


def _quota_exhausted(body: dict[str, Any]) -> bool:
    limits = body.get("limits")
    if not isinstance(limits, dict):
        return False
    if str(limits.get("has_limit", "")).upper() != "Y":
        return False
    left = parse_decimal_field(limits.get("left_limit_quant"))
    return left is not None and left <= 0


def fetch_{fn_name}_pages(
    *,
    filial_id: str,
    payload: dict[str, Any] | None = None,
    username: str | None = None,
    password: str | None = None,
    max_pages: int = 1,
    transport: httpx.BaseTransport | None = None,
) -> list[dict[str, Any]]:
    """Fetch bounded page(s) using HTTPS, strict redirect rejection, and quota checks."""
    if not BASE_URL.startswith("https://"):
        raise ValueError("HTTPS is mandatory")
    if not filial_id.strip():
        raise ValueError("filial_id must not be empty")

    req_body = dict(payload or json.loads({json.dumps(sample_payload_json)}))
    validate_read_request(req_body)

    user = username if username is not None else os.environ.get("SMARTUP_API_USER", "<USER>")
    pwd = password if password is not None else os.environ.get("SMARTUP_API_PASSWORD", "<PASSWORD>")
    headers = {{
        "Content-Type": "application/json",
        "filial_id": filial_id,
        "project_code": PROJECT_CODE,
    }}

    results: list[dict[str, Any]] = []
    cursor = "0"
    offset = int(req_body.get("offset", 0) or 0) if PAGINATION_MODE == "offset-limit" else 0
    page_number = (
        int(req_body.get("page_number", 1) or 1) if PAGINATION_MODE == "page-number" else 1
    )

    with httpx.Client(
        base_url=BASE_URL,
        auth=(user, pwd),
        timeout=30.0,
        verify=True,
        follow_redirects=False,
        transport=transport,
    ) as client:
        for _ in range(max_pages):
            page_headers = dict(headers)
            page_body = dict(req_body)
            if PAGINATION_MODE == "cursor-headers":
                page_headers["cursor"] = cursor
                page_headers["limit"] = str(page_body.pop("limit", 100))
            elif PAGINATION_MODE == "offset-limit":
                page_body["offset"] = offset
                page_body.setdefault("limit", 10)
            elif PAGINATION_MODE == "page-number":
                page_body["page_number"] = page_number

            resp = client.post(ENDPOINT_PATH, headers=page_headers, json=page_body)
            if 300 <= resp.status_code < 400:
                raise RuntimeError("Credential-bearing HTTP redirect rejected")
            if resp.status_code in (401, 403):
                raise PermissionError(f"Access denied: HTTP {{resp.status_code}}")
            if resp.status_code == 429:
                raise RuntimeError("Rate limited (HTTP 429); stopping batch cleanly")
            if resp.status_code >= 400:
                raise RuntimeError(f"HTTP error {{resp.status_code}}")

            data = resp.json()
            app_err = _extract_app_error(data)
            if app_err:
                raise RuntimeError(f"SmartUp HTTP 200 error classification: {{app_err}}")

            results.append(data)
            if _quota_exhausted(data):
                break

            if PAGINATION_MODE == "cursor-headers":
                meta = data.get("meta") if isinstance(data.get("meta"), dict) else {{}}
                next_cur = str(meta.get("next_cursor", "-1"))
                if next_cur in ("", "-1"):
                    break
                cursor = next_cur
            elif PAGINATION_MODE == "offset-limit":
                rows = data.get(PRIMARY_COLLECTION_KEY)
                limit_val = int(page_body.get("limit", 10))
                if not isinstance(rows, list) or len(rows) < limit_val:
                    break
                offset += limit_val
            elif PAGINATION_MODE == "page-number":
                rows = data.get(PRIMARY_COLLECTION_KEY)
                if not isinstance(rows, list) or not rows:
                    break
                page_number += 1
            else:
                break

    return results
'''


def _render_js_or_ts(
    op: OperationSpec,
    *,
    typescript: bool,
    project_code: str,
    sample_payload_json: str,
    warnings: tuple[str, ...],
) -> str:
    fn = _camel_case(op.id)
    is_write = op.risk != OperationRisk.READ
    warning_block = "\n".join(f" * - {w}" for w in warnings)
    collection_key = op.response_schema.primary_collection_key or "data"
    type_decl = (
        "\nexport interface SmartUpResponse {\n"
        f"  {collection_key}?: Array<Record<string, unknown>>;\n"
        "  meta?: { next_cursor?: string };\n"
        "  limits?: { has_limit?: string; left_limit_quant?: number | string };\n"
        "  error_code?: string | number;\n"
        "  error?: unknown;\n"
        "  errors?: unknown[];\n"
        "}\n"
        if typescript
        else ""
    )
    param_sig = (
        "params: { filialId: string; payload?: Record<string, unknown>; maxPages?: number }"
        if typescript
        else "params"
    )
    ret_sig = ": Promise<SmartUpResponse[]>" if typescript else ""
    payload_ret_sig = ": Record<string, unknown>" if typescript else ""

    if is_write:
        return f'''/**
 * Prepared validation/dry-run helper for SmartUp `{op.id}` ({op.risk.value}).
{warning_block}
 */
const BASE_URL = "{DEFAULT_BASE_URL}";
const ENDPOINT_PATH = "{op.path}";
const PROJECT_CODE = "{project_code}";
const WRITE_EXECUTION_ENABLED = false;

export function prepare{fn[0].upper() + fn[1:]}({param_sig}){payload_ret_sig} {{
  const {{ filialId, payload = {sample_payload_json} }} = params;
  if (!BASE_URL.startsWith("https://")) {{
    throw new Error("HTTPS is required");
  }}
  if (!filialId || !filialId.trim()) {{
    throw new Error("filialId header is required");
  }}
  if (!WRITE_EXECUTION_ENABLED) {{
    return {{
      executed: false,
      reason: "Write execution is disabled; network mutation skipped.",
      targetUrl: `${{BASE_URL}}${{ENDPOINT_PATH}}`,
      headers: {{
        "Content-Type": "application/json",
        filial_id: filialId,
        project_code: PROJECT_CODE,
        Authorization: "[REDACTED]",
      }},
      payload,
    }};
  }}
  throw new Error("Write execution is disabled without trusted approval boundary");
}}
'''

    str_ann = ": string" if typescript else ""
    unk_ann = ": unknown" if typescript else ""
    str_null_ann = ": string | null" if typescript else ""
    rec_cast = " as Record<string, unknown>" if typescript else ""
    return f'''/**
 * Generated bounded read client for SmartUp `{op.id}` ({op.api_version.value}).
{warning_block}
 */
const BASE_URL = "{DEFAULT_BASE_URL}";
const ENDPOINT_PATH = "{op.path}";
const PROJECT_CODE = "{project_code}";
const PAGINATION_MODE = "{op.pagination.mode}";
const PRIMARY_COLLECTION_KEY = "{collection_key}";
const REQUIRED_FIELDS = {json.dumps(op.required_parameters)};
{type_decl}
export function redactSecretHeader(raw{str_ann}){str_ann} {{
  return raw.replace(/(basic|bearer)\\s+[A-Za-z0-9+/=._-]+/gi, "$1 [REDACTED]");
}}

export function parseNumericString(raw{unk_ann}){str_null_ann} {{
  if (raw === null || raw === undefined || raw === "") return null;
  const text = String(raw).trim();
  if (!/^-?\\d+(?:\\.\\d+)?$/.test(text)) {{
    throw new Error("Invalid decimal numeric string");
  }}
  return text; // Preserve exact decimal digits / leading-zero IDs without float drift
}}

export async function fetch{fn[0].upper() + fn[1:]}({param_sig}){ret_sig} {{
  const {{ filialId, payload = {sample_payload_json}, maxPages = 1 }} = params;
  if (!BASE_URL.startsWith("https://")) throw new Error("HTTPS is required");
  if (!filialId || !filialId.trim()) throw new Error("filialId is required");
  for (const reqField of REQUIRED_FIELDS) {{
    if (!(reqField in payload) || payload[reqField] === "" || payload[reqField] == null) {{
      throw new Error(`Missing required parameter: ${{reqField}}`);
    }}
  }}

  const user = process.env.SMARTUP_API_USER || "<USER>";
  const pass = process.env.SMARTUP_API_PASSWORD || "<PASSWORD>";
  const auth = Buffer.from(`${{user}}:${{pass}}`, "utf8").toString("base64");

  const pages{": SmartUpResponse[]" if typescript else ""} = [];
  let cursor = "0";
  let offset = Number((payload.offset ?? 0));
  let pageNumber = Number((payload.page_number ?? 1));

  for (let i = 0; i < maxPages; i += 1) {{
    const headers{": Record<string, string>" if typescript else ""} = {{
      "Content-Type": "application/json",
      Authorization: `Basic ${{auth}}`,
      filial_id: filialId,
      project_code: PROJECT_CODE,
    }};
    const body = {{ ...payload }};
    if (PAGINATION_MODE === "cursor-headers") {{
      headers.cursor = cursor;
      headers.limit = String(body.limit ?? 100);
      delete body.limit;
    }} else if (PAGINATION_MODE === "offset-limit") {{
      body.offset = offset;
      body.limit = body.limit ?? 10;
    }} else if (PAGINATION_MODE === "page-number") {{
      body.page_number = pageNumber;
    }}

    const res = await fetch(`${{BASE_URL}}${{ENDPOINT_PATH}}`, {{
      method: "POST",
      headers,
      body: JSON.stringify(body),
      redirect: "error",
      signal: AbortSignal.timeout(30_000),
    }});
    if (res.status === 401 || res.status === 403 || res.status === 429 || !res.ok) {{
      throw new Error(`HTTP request halted with status ${{res.status}}`);
    }}
    const data = await res.json(){(" as SmartUpResponse") if typescript else ""};
    const hasAppErr =
      Boolean(data.error) ||
      (Boolean(data.error_code) && data.error_code !== "0") ||
      (Array.isArray(data.errors) && data.errors.length > 0);
    if (hasAppErr) {{
      throw new Error("SmartUp HTTP 200 application error detected");
    }}
    pages.push(data);

    if (String(data.limits?.has_limit || "").toUpperCase() === "Y") {{
      const left = parseNumericString(data.limits?.left_limit_quant);
      if (left !== null && Number(left) <= 0) break;
    }}
    if (PAGINATION_MODE === "cursor-headers") {{
      const nextCursor = String(data.meta?.next_cursor ?? "-1");
      if (!nextCursor || nextCursor === "-1") break;
      cursor = nextCursor;
    }} else if (PAGINATION_MODE === "offset-limit") {{
      const rows = (data{rec_cast})[PRIMARY_COLLECTION_KEY];
      const lim = Number(body.limit ?? 10);
      if (!Array.isArray(rows) || rows.length < lim) break;
      offset += lim;
    }} else if (PAGINATION_MODE === "page-number") {{
      const rows = (data{rec_cast})[PRIMARY_COLLECTION_KEY];
      if (!Array.isArray(rows) || rows.length === 0) break;
      pageNumber += 1;
    }} else {{
      break;
    }}
  }}
  return pages;
}}
'''


def _render_curl(
    op: OperationSpec,
    *,
    project_code: str,
    sample_payload_json: str,
    warnings: tuple[str, ...],
) -> str:
    warn_lines = "\n".join(f"# {w}" for w in warnings)
    extra_headers = ""
    if op.pagination.mode == "cursor-headers":
        extra_headers = '  -H "cursor: 0" \\\n  -H "limit: 10" \\\n'
    if op.risk != OperationRisk.READ:
        return f"""{warn_lines}
# WRITE EXECUTION DISABLED: inspect validated JSON payload below; do NOT POST blindly.
cat <<'EOF'
{sample_payload_json}
EOF
"""

    return f"""{warn_lines}
curl --fail-with-body --show-error --silent \\
  --proto '=https' --tlsv1.2 \\
  --connect-timeout 10 --max-time 30 \\
  -X POST "{DEFAULT_BASE_URL}{op.path}" \\
  -u "<SMARTUP_USERNAME>:<SMARTUP_PASSWORD>" \\
  -H "Content-Type: application/json" \\
  -H "filial_id: <SMARTUP_FILIAL_ID>" \\
  -H "project_code: {project_code}" \\
{extra_headers}  -d '{sample_payload_json}'
"""


def generate_code(
    catalog: CatalogDocument,
    operation_id: str,
    language: Language,
    *,
    unresolved_ambiguities: int = 0,
) -> GeneratedCodeArtifact:
    """Generate safe, offline integration code for one documented catalog operation."""
    if language not in SUPPORTED_LANGUAGES:
        raise ValueError(
            f"Unsupported language '{language}'; expected one of {SUPPORTED_LANGUAGES}"
        )
    op = next((o for o in catalog.operations if o.id == operation_id), None)
    if op is None:
        raise KeyError(f"Unknown SmartUp operation: {operation_id}")
    if op.verification_status.value == "unsupported":
        raise ValueError(
            f"Operation '{operation_id}' is confirmed unsupported and cannot generate client code."
        )

    project_code = resolve_project_code(op)
    warnings = _build_warnings(op, unresolved_ambiguities=unresolved_ambiguities)
    sample_payload = _sanitized_sample_payload(op)
    sample_payload_json = json.dumps(sample_payload, indent=2, ensure_ascii=False)

    if language == "python":
        code = _render_python(
            op,
            project_code=project_code,
            sample_payload_json=sample_payload_json,
            warnings=warnings,
        )
    elif language == "javascript":
        code = _render_js_or_ts(
            op,
            typescript=False,
            project_code=project_code,
            sample_payload_json=sample_payload_json,
            warnings=warnings,
        )
    elif language == "typescript":
        code = _render_js_or_ts(
            op,
            typescript=True,
            project_code=project_code,
            sample_payload_json=sample_payload_json,
            warnings=warnings,
        )
    else:
        code = _render_curl(
            op,
            project_code=project_code,
            sample_payload_json=sample_payload_json,
            warnings=warnings,
        )

    return GeneratedCodeArtifact(
        operation_id=op.id,
        language=language,
        risk=op.risk.value,
        api_version=op.api_version.value,
        pagination_mode=op.pagination.mode,
        write_execution_disabled=op.risk != OperationRisk.READ,
        warnings=warnings,
        code=code,
    )
