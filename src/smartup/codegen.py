"""Safe offline code generation toolkit for documented SmartUp API operations.

Implements F38 (strict mock/educational/future-authorized boundaries), F40 (shell-safe
POSIX/Bash and PowerShell cURL serialization without CLI secrets), and F41 (operation-
specific hierarchical validation, date checks, cursor-cycle & duplicate detection, org
isolation, quota guards, and completeness tracking). Write execution remains disabled.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Literal

from smartup.models import CatalogDocument, FieldSummary, OperationRisk, OperationSpec
from smartup.read_verifier import OrgScopeModel, classify_org_scope_model, resolve_project_code
from smartup.security import DEFAULT_BASE_URL

Language = Literal["python", "javascript", "typescript", "curl"]
TemplateCategory = Literal["educational", "mock_executable", "future_authorized"]
ShellTarget = Literal["bash", "powershell"]

SUPPORTED_LANGUAGES: tuple[Language, ...] = ("python", "javascript", "typescript", "curl")
SUPPORTED_CATEGORIES: tuple[TemplateCategory, ...] = (
    "educational",
    "mock_executable",
    "future_authorized",
)
SUPPORTED_SHELLS: tuple[ShellTarget, ...] = ("bash", "powershell")


@dataclass(frozen=True)
class GeneratedCodeArtifact:
    """Rendered integration code snippet plus explicit verification & safety metadata."""

    operation_id: str
    language: Language
    template_category: TemplateCategory
    shell_target: ShellTarget | None
    risk: str
    api_version: str
    pagination_mode: str
    write_execution_disabled: bool
    live_transport_blocked: bool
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


def _posix_single_quote(value: str) -> str:
    """Escape a literal string for single-quoted POSIX/Bash arguments ($ safe)."""
    return "'" + value.replace("'", "'\"'\"'") + "'"


def _powershell_single_quote(value: str) -> str:
    """Escape a literal string for PowerShell single-quoted literals ($ safe)."""
    return "'" + value.replace("'", "''") + "'"


def _sanitized_sample_payload(op: OperationSpec) -> Any:
    if op.synthetic_request_example is None:
        return {}
    if isinstance(op.synthetic_request_example, list):
        return op.synthetic_request_example[:1]
    payload = dict(op.synthetic_request_example)
    if op.pagination.mode == "offset-limit":
        payload.setdefault("limit", 10)
        payload.setdefault("offset", 0)
    elif op.pagination.mode == "page-number":
        payload.setdefault("page_number", 1)
    return payload


def _extract_date_fields(
    fields: list[FieldSummary],
    *,
    date_time_note: str | None = None,
    prefix: str = "",
) -> dict[str, str]:
    out: dict[str, str] = {}
    note_l = (date_time_note or "").lower()
    for f in fields:
        path = f"{prefix}.{f.name}" if prefix else f.name
        ft_l = f.type.lower()
        if "date" in ft_l or "dd.mm.yyyy" in ft_l:
            fmt = f.type
            if fmt == "date":
                if "dd/mm/yyyy" in note_l:
                    fmt = "date(dd/mm/yyyy)"
                elif "yyyy-mm-ddthh24:mi:ss" in note_l:
                    fmt = "date(yyyy-mm-ddThh24:mi:ss)"
            out[path] = fmt
        if f.children:
            out.update(
                _extract_date_fields(f.children, date_time_note=date_time_note, prefix=path)
            )
    return out


def _extract_required_paths(fields: list[FieldSummary], prefix: str = "") -> list[str]:
    paths: list[str] = []
    for f in fields:
        path = f"{prefix}.{f.name}" if prefix else f.name
        if f.required == "required":
            paths.append(path)
        if f.children:
            paths.extend(_extract_required_paths(f.children, path))
    return paths


def _page_limit_ceiling(op: OperationSpec) -> int | None:
    if op.pagination.mode == "cursor-headers":
        return 1000
    if op.pagination.mode == "offset-limit":
        return 100
    if op.pagination.mode == "page-number":
        return 100
    return None


def _auto_ambiguity_count(op: OperationSpec) -> int:
    return len(op.request_schema.unknown_semantics_notes or []) + len(
        op.response_schema.unknown_semantics_notes or []
    )


def _build_warnings(op: OperationSpec, category: TemplateCategory) -> tuple[str, ...]:
    amb_count = _auto_ambiguity_count(op)
    warnings: list[str] = [
        f"Template category: {category} (alpha posture: enabled={op.enabled}, "
        f"live_verified={op.live_verified}).",
        f"Catalog status: {op.verification_status.value}.",
        f"Assumptions/limitations: {op.limitations}",
    ]
    if amb_count > 0:
        warnings.append(
            f"Catalog records {amb_count} official documentation ambiguity note(s); "
            "validate row schemas before relying on unverified fields."
        )
    if op.pagination.mode == "default-30-day-window":
        warnings.append(
            "Endpoint silently defaults to a 30-day window without explicit bounded dates."
        )
    if op.date_time_formats:
        warnings.append(f"Documented date/time formats: {op.date_time_formats}.")
    if op.risk != OperationRisk.READ:
        warnings.append(
            "WRITE/DESTRUCTIVE OPERATION: validation/preparation only; write execution disabled."
        )
    return tuple(warnings)


def _render_python(
    op: OperationSpec,
    *,
    category: TemplateCategory,
    project_code: str,
    sample_payload_json: str,
    warnings: tuple[str, ...],
) -> str:
    fn_name = _safe_identifier(op.id)
    is_write = op.risk != OperationRisk.READ
    warning_block = "\n".join(f"# - {w}" for w in warnings)
    collection_key = op.response_schema.primary_collection_key or "data"
    req_envelope = op.response_schema.envelope_keys
    req_root_fields = op.required_parameters
    date_fields = _extract_date_fields(
        op.request_schema.fields, date_time_note=op.date_time_formats
    )
    allowed_roots = op.request_schema.root_keys
    page_ceiling = _page_limit_ceiling(op)
    org_model = classify_org_scope_model(op).value
    is_global_ref = org_model == OrgScopeModel.COMPANY_GLOBAL_REFERENCE.value
    supports_short_page_done = op.pagination.mode == "offset-limit"
    row_id_hints = [
        k
        for k in ("deal_id", "product_id", "person_id", "contract_id", "code", "external_id")
        if any(k in rf for rf in _extract_required_paths(op.response_schema.fields) + ["code"])
    ]

    if is_write:
        return f'''"""Write preparation template for SmartUp `{op.id}` ({category}).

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
TEMPLATE_CATEGORY = "{category}"
WRITE_EXECUTION_ENABLED = False  # Disabled in public alpha; requires trusted F34 approval.


def prepare_{fn_name}(
    payload: dict[str, Any] | list[Any],
    filial_id: str,
) -> dict[str, Any]:
    """Validate hierarchical contract and compute payload hash without sending writes."""
    if payload is None:
        raise ValueError("Payload is missing; empty/None payloads are distinct and rejected")
    target_url = validate_api_url(f"{{BASE_URL}}{{ENDPOINT_PATH}}")
    if not filial_id.strip():
        raise ValueError("filial_id is required for organization scope binding")

    catalog = load_catalog()
    op = next(item for item in catalog.operations if item.id == "{op.id}")
    errors = validate_request_contract(op, payload)
    if errors:
        raise ValueError(f"Hierarchical request validation failed: {{errors}}")

    return {{
        "executed": False,
        "template_category": TEMPLATE_CATEGORY,
        "reason": "Write execution is disabled in v0.4.0-alpha.",
        "operation_id": op.id,
        "target_url": target_url,
        "headers": {{
            "Content-Type": "application/json",
            "filial_id": filial_id,
            "project_code": PROJECT_CODE,
            "Authorization": "[REDACTED]",
        }},
        "payload_hash": canonical_payload_hash(payload),
    }}


if __name__ == "__main__":
    sample = json.loads({json.dumps(sample_payload_json)})
    print(json.dumps(prepare_{fn_name}(sample, "<SYNTHETIC_FILIAL_ID>"), indent=2))
'''

    if category == "educational":
        return f'''"""EDUCATIONAL EXAMPLE ONLY (NON-EXECUTABLE) for SmartUp `{op.id}`.

{warning_block}
"""

CONCEPTUAL_REQUEST = {{
    "method": "POST",
    "url": "{DEFAULT_BASE_URL}{op.path}",
    "headers": {{
        "Content-Type": "application/json",
        "filial_id": "<YOUR_FILIAL_ID>",
        "project_code": "{project_code}",
        "Authorization": "Basic <BASE64_CREDENTIALS>",
    }},
    "pagination_mode": "{op.pagination.mode}",
    "org_scope_model": "{org_model}",
    "sample_body": {sample_payload_json},
}}
'''

    live_guard_code = (
        "    if authorization is None:\n"
        "        raise PermissionError(\n"
        '            "Live execution requires LiveAuthorizationBoundary clearance."\n'
        "        )\n"
        "    if transport is None or not isinstance(transport, httpx.MockTransport):\n"
        '        raise PermissionError("v0.4.0-alpha requires MockTransport or Phase 2+ wiring.")\n'
        if category == "future_authorized"
        else "    if not isinstance(transport, httpx.MockTransport):\n"
        "        raise PermissionError(\n"
        '            "Live SmartUp HTTP execution is disabled in v0.4.0-alpha; "\n'
        '            "pass httpx.MockTransport exclusively."\n'
        "        )\n"
    )
    extra_param = ",\n    authorization: Any = None" if category == "future_authorized" else ""

    return f'''"""Operation-specific SmartUp client for `{op.id}` ({category}).

{warning_block}
"""

from __future__ import annotations

import json
import re
from decimal import Decimal
from typing import Any

import httpx

BASE_URL = "{DEFAULT_BASE_URL}"
ENDPOINT_PATH = "{op.path}"
PROJECT_CODE = "{project_code}"
TEMPLATE_CATEGORY = "{category}"
PAGINATION_MODE = "{op.pagination.mode}"
MAX_PAGE_LIMIT = {page_ceiling!r}
SUPPORTS_SHORT_PAGE_COMPLETION = {supports_short_page_done!r}
ORG_SCOPE_MODEL = "{org_model}"
IS_GLOBAL_REFERENCE = {is_global_ref!r}
REQUIRED_ROOT_FIELDS = {req_root_fields!r}
ALLOWED_ROOT_KEYS = {allowed_roots!r}
REQUIRED_ENVELOPE_KEYS = {req_envelope!r}
PRIMARY_COLLECTION_KEY = "{collection_key}"
DATE_FIELD_FORMATS = {date_fields!r}
ROW_ID_HINTS = {row_id_hints!r}

_DATE_PATTERNS = {{
    "dd.mm.yyyy": re.compile(r"^\\d{{2}}\\.\\d{{2}}\\.\\d{{4}}$"),
    "dd.mm.yyyy hh24:mi:ss": re.compile(
        r"^\\d{{2}}\\.\\d{{2}}\\.\\d{{4}} \\d{{2}}:\\d{{2}}:\\d{{2}}$"
    ),
    "dd/mm/yyyy": re.compile(r"^\\d{{2}}/\\d{{2}}/\\d{{4}}$"),
    "yyyy-mm-ddthh24:mi:ss": re.compile(
        r"^\\d{{4}}-\\d{{2}}-\\d{{2}}T\\d{{2}}:\\d{{2}}:\\d{{2}}$"
    ),
}}
_AUTH_SECRET_RE = re.compile(r"(?i)(basic|bearer)\\s+[A-Za-z0-9+/=._-]+")


def redact_sensitive(text: str) -> str:
    return _AUTH_SECRET_RE.sub(r"\\1 [REDACTED]", text)


def parse_decimal_field(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("Boolean is invalid for Decimal field")
    return Decimal(str(value).strip())


def preserve_identifier(value: Any) -> str:
    """Keep identifiers as strings so leading zeros such as '001' never drop."""
    if value is None:
        return ""
    return str(value)


def validate_read_request(payload: Any) -> None:
    if payload is None:
        raise ValueError("Request payload cannot be None; empty dict {{}} and missing differ")
    if not isinstance(payload, dict):
        raise ValueError("Read payload must be a JSON object")
    if PAGINATION_MODE == "default-30-day-window" and len(payload) == 0:
        raise ValueError("Empty {{}} payload blocked on 30-day window export")
    if ALLOWED_ROOT_KEYS:
        unknown = [k for k in payload if k not in ALLOWED_ROOT_KEYS]
        if unknown:
            raise ValueError(f"Unsupported request field(s): {{unknown}}")
    for req in REQUIRED_ROOT_FIELDS:
        if req not in payload or payload[req] in (None, ""):
            raise ValueError(f"Missing required parameter: {{req}}")
    if MAX_PAGE_LIMIT is not None and "limit" in payload and payload["limit"] is not None:
        if int(payload["limit"]) <= 0 or int(payload["limit"]) > MAX_PAGE_LIMIT:
            raise ValueError(f"limit must be 1..{{MAX_PAGE_LIMIT}}")
    for field_name, fmt_label in DATE_FIELD_FORMATS.items():
        if "." not in field_name and field_name in payload and payload[field_name]:
            raw_date = str(payload[field_name])
            pat = None
            for k, rx in _DATE_PATTERNS.items():
                if k in fmt_label.lower():
                    pat = rx
            if pat is not None and not pat.fullmatch(raw_date):
                raise ValueError(f"Invalid date format for {{field_name}}: expected {{fmt_label}}")


def _extract_app_error(body: Any) -> str | None:
    if not isinstance(body, dict):
        return "invalid_json_root"
    if body.get("error") not in (None, "", False):
        return "application_error_field"
    if body.get("error_code") not in (None, "", 0, "0"):
        return f"app_error_code_{{body.get('error_code')}}"
    errs = body.get("errors")
    if isinstance(errs, list) and errs:
        return "application_errors_non_empty"
    return None


def _check_quota_stop(body: dict[str, Any], *, quota_floor: int) -> tuple[bool, str | None]:
    limits = body.get("limits")
    if limits is None:
        return False, None
    if not isinstance(limits, dict):
        return True, "invalid_limits_object"
    has_limit = str(limits.get("has_limit", "")).upper()
    if has_limit == "Y":
        raw_left = limits.get("left_limit_quant")
        if raw_left in (None, ""):
            return True, "unknown_quota_state"
        left = parse_decimal_field(raw_left)
        if left is None or left <= quota_floor:
            return True, "quota_floor_reached"
    return False, None


def fetch_{fn_name}_pages(
    *,
    filial_id: str,
    payload: dict[str, Any]{extra_param},
    allowed_filial_ids: set[str] | frozenset[str] | None = None,
    max_pages: int = 5,
    page_size: int = 100,
    quota_floor: int = 0,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Fetch bounded pages safely and return completeness + duplicate + org diagnostics."""
{live_guard_code}    if not BASE_URL.startswith("https://"):
        raise ValueError("HTTPS is mandatory")
    if not filial_id.strip():
        raise ValueError("filial_id is required")
    if max_pages <= 0:
        raise ValueError("max_pages must be >= 1")
    if MAX_PAGE_LIMIT is not None and (page_size <= 0 or page_size > MAX_PAGE_LIMIT):
        raise ValueError(f"page_size must be 1..{{MAX_PAGE_LIMIT}}")

    req_body = dict(payload)
    validate_read_request(req_body)
    permitted_filials = frozenset(allowed_filial_ids or {{filial_id}})

    headers = {{
        "Content-Type": "application/json",
        "filial_id": filial_id,
        "project_code": PROJECT_CODE,
        "Authorization": "Basic [MOCK_TRANSPORT_ONLY]",
    }}

    pages: list[dict[str, Any]] = []
    all_rows: list[dict[str, Any]] = []
    seen_cursors: set[str] = set()
    seen_row_keys: set[str] = set()
    duplicate_row_keys: list[str] = []

    cursor = "0"
    offset = int(req_body.get("offset", 0) or 0) if PAGINATION_MODE == "offset-limit" else 0
    page_number = (
        int(req_body.get("page_number", 1) or 1) if PAGINATION_MODE == "page-number" else 1
    )
    completed = False
    incomplete_reason: str | None = None

    with httpx.Client(
        base_url=BASE_URL,
        timeout=30.0,
        verify=True,
        follow_redirects=False,
        transport=transport,
    ) as client:
        for page_idx in range(max_pages):
            page_headers = dict(headers)
            page_body = dict(req_body)
            if PAGINATION_MODE == "cursor-headers":
                if cursor in seen_cursors:
                    incomplete_reason = "cursor_cycle_detected"
                    break
                seen_cursors.add(cursor)
                page_headers["cursor"] = cursor
                page_headers["limit"] = str(min(page_size, MAX_PAGE_LIMIT or 1000))
            elif PAGINATION_MODE == "offset-limit":
                page_body["offset"] = offset
                page_body.setdefault("limit", min(page_size, MAX_PAGE_LIMIT or 100))
            elif PAGINATION_MODE == "page-number":
                page_body["page_number"] = page_number

            resp = client.post(ENDPOINT_PATH, headers=page_headers, json=page_body)
            if 300 <= resp.status_code < 400:
                raise RuntimeError("Credential-bearing redirect rejected")
            if resp.status_code in (401, 403):
                raise PermissionError(f"Access denied: HTTP {{resp.status_code}}")
            if resp.status_code == 429:
                incomplete_reason = "rate_limited_429"
                break
            if resp.status_code >= 400:
                raise RuntimeError(f"HTTP error {{resp.status_code}}")

            data = resp.json()
            app_err = _extract_app_error(data)
            if app_err:
                raise RuntimeError(f"SmartUp HTTP 200 application error: {{app_err}}")

            for env_key in REQUIRED_ENVELOPE_KEYS:
                if env_key not in data:
                    raise ValueError(f"Missing required envelope key: {{env_key}}")

            rows = data.get(PRIMARY_COLLECTION_KEY)
            if not isinstance(rows, list):
                raise ValueError(f"Collection '{{PRIMARY_COLLECTION_KEY}}' must be a list")

            for row in rows:
                if not isinstance(row, dict):
                    raise ValueError("Response collection row must be a JSON object")
                if not IS_GLOBAL_REFERENCE:
                    row_filial = row.get("filial_id") or row.get("filial_code")
                    if row_filial is not None and str(row_filial) not in permitted_filials:
                        raise PermissionError("Organization scope mismatch in returned row")
                key_parts = [preserve_identifier(row.get(k)) for k in ROW_ID_HINTS if k in row]
                row_sig = "|".join(key_parts) if key_parts else json.dumps(row, sort_keys=True)
                if row_sig in seen_row_keys:
                    duplicate_row_keys.append(row_sig)
                else:
                    seen_row_keys.add(row_sig)
                all_rows.append(row)

            pages.append(data)

            stop_quota, quota_reason = _check_quota_stop(data, quota_floor=quota_floor)
            if stop_quota:
                incomplete_reason = quota_reason
                break

            if PAGINATION_MODE == "cursor-headers":
                meta = data.get("meta") if isinstance(data.get("meta"), dict) else {{}}
                next_cur = str(meta.get("next_cursor", "-1"))
                if next_cur in ("", "-1"):
                    completed = True
                    break
                if next_cur in seen_cursors:
                    incomplete_reason = "cursor_cycle_detected"
                    break
                cursor = next_cur
            elif PAGINATION_MODE == "offset-limit":
                lim = int(page_body.get("limit", 10))
                if SUPPORTS_SHORT_PAGE_COMPLETION and len(rows) < lim:
                    completed = True
                    break
                offset += lim
            elif PAGINATION_MODE == "page-number":
                if not rows:
                    completed = True
                    break
                page_number += 1
            else:
                completed = True
                break

            if page_idx == max_pages - 1:
                incomplete_reason = "max_pages_budget_reached"

    return {{
        "operation_id": "{op.id}",
        "completed": completed,
        "incomplete_reason": incomplete_reason,
        "pages": pages,
        "rows": all_rows,
        "total_rows": len(all_rows),
        "duplicate_row_keys": duplicate_row_keys,
    }}
'''


def _render_js_or_ts(
    op: OperationSpec,
    *,
    typescript: bool,
    category: TemplateCategory,
    project_code: str,
    sample_payload_json: str,
    warnings: tuple[str, ...],
) -> str:
    fn = _camel_case(op.id)
    fn_cap = fn[0].upper() + fn[1:]
    is_write = op.risk != OperationRisk.READ
    warning_block = "\n".join(f" * - {w}" for w in warnings)
    collection_key = op.response_schema.primary_collection_key or "data"
    env_keys = json.dumps(op.response_schema.envelope_keys)
    page_ceiling = _page_limit_ceiling(op)
    allowed_roots = json.dumps(op.request_schema.root_keys)
    org_model = classify_org_scope_model(op).value
    is_global_js = "true" if org_model == OrgScopeModel.COMPANY_GLOBAL_REFERENCE.value else "false"
    supports_short_js = "true" if op.pagination.mode == "offset-limit" else "false"

    target_base_url = (
        "https://mock.smartup.invalid" if category == "mock_executable" else DEFAULT_BASE_URL
    )
    type_block = (
        "\nexport interface SmartUpResponse {\n"
        f"  {collection_key}?: Array<Record<string, unknown>>;\n"
        "  meta?: { next_cursor?: string };\n"
        "  limits?: { has_limit?: string; left_limit_quant?: number | string };\n"
        "  error_code?: string | number;\n"
        "  error?: unknown;\n"
        "  errors?: unknown[];\n"
        "  [key: string]: unknown;\n"
        "}\n\n"
        "export type RawMockFetchFn = (url: string, init: RequestInit) => Promise<Response>;\n"
        "export type MockFetchFn = RawMockFetchFn & { readonly isMockTransport: true };\n\n"
        "export interface ExportRunResult {\n"
        "  operationId: string;\n"
        "  completed: boolean;\n"
        "  incompleteReason: string | null;\n"
        "  pages: SmartUpResponse[];\n"
        "  rows: Array<Record<string, unknown>>;\n"
        "  duplicateRowKeys: string[];\n"
        "}\n"
        if typescript
        else ""
    )

    if is_write:
        sig = (
            "params: { filialId: string; payload: Record<string, unknown> | Array<unknown> }"
            if typescript
            else "params"
        )
        ret = ": Record<string, unknown>" if typescript else ""
        return f'''/**
 * Write preparation helper for SmartUp `{op.id}` ({category}).
{warning_block}
 */
const BASE_URL = "{target_base_url}";
const ENDPOINT_PATH = "{op.path}";
const PROJECT_CODE = "{project_code}";
const WRITE_EXECUTION_ENABLED = false;

export function prepare{fn_cap}({sig}){ret} {{
  const {{ filialId, payload }} = params;
  if (!BASE_URL.startsWith("https://")) throw new Error("HTTPS is required");
  if (!filialId || !filialId.trim()) throw new Error("filialId is required");
  if (payload === undefined || payload === null) throw new Error("payload is required");
  if (!WRITE_EXECUTION_ENABLED) {{
    return {{
      executed: false,
      templateCategory: "{category}",
      reason: "Write execution disabled in v0.4.0-alpha.",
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
  throw new Error("Write execution is disabled without F34 approval authority");
}}
'''

    if category == "educational":
        return f'''/**
 * EDUCATIONAL EXAMPLE ONLY (NON-EXECUTABLE) for SmartUp `{op.id}`.
{warning_block}
 */
export const conceptual{fn_cap}Spec = {{
  method: "POST",
  url: "{DEFAULT_BASE_URL}{op.path}",
  headers: {{
    "Content-Type": "application/json",
    filial_id: "<YOUR_FILIAL_ID>",
    project_code: "{project_code}",
    Authorization: "Basic <CREDENTIALS>",
  }},
  paginationMode: "{op.pagination.mode}",
  samplePayload: {sample_payload_json},
}};
'''

    auth_sig = "  authorization?: unknown;\n" if category == "future_authorized" else ""
    sig = (
        "params: {\n"
        "  filialId: string;\n"
        "  payload: Record<string, unknown>;\n"
        "  fetchImpl?: MockFetchFn;\n"
        f"{auth_sig}"
        "  allowedFilialIds?: string[];\n"
        "  maxPages?: number;\n"
        "  pageSize?: number;\n"
        "  quotaFloor?: number;\n"
        "}"
        if typescript
        else "params"
    )
    ret = ": Promise<ExportRunResult>" if typescript else ""
    str_t = ": string" if typescript else ""
    unk_t = ": unknown" if typescript else ""
    sn_t = ": string | null" if typescript else ""
    pages_t = ": SmartUpResponse[]" if typescript else ""
    rows_t = ": Array<Record<string, unknown>>" if typescript else ""
    headers_t = ": Record<string, string>" if typescript else ""
    str_arr_t = ": string[]" if typescript else ""
    set_str_t = "<string>" if typescript else ""
    rec_t = " as Record<string, unknown>" if typescript else ""
    mock_fn_param = "handler: RawMockFetchFn" if typescript else "handler"
    mock_fn_ret = ": MockFetchFn" if typescript else ""
    const_cast = " as const" if typescript else ""
    mock_flag_expr = (
        "(fetchImpl as { isMockTransport?: boolean }).isMockTransport !== true"
        if typescript
        else "fetchImpl.isMockTransport !== true"
    )
    future_auth_destruct = (
        "    authorization,\n" if category == "future_authorized" else ""
    )
    live_guard_js = (
        "  if (!authorization) {\n"
        '    throw new Error("Live execution requires LiveAuthorizationBoundary clearance.");\n'
        "  }\n"
        "  throw new Error(\n"
        '    "Live SmartUp execution is disabled in v0.4.0-alpha "'
        ' + "pending Phase 2+ SDK authorization."\n'
        "  );\n"
        if category == "future_authorized"
        else ""
    )

    return f'''/**
 * Operation-specific bounded read template for SmartUp `{op.id}` ({category}).
 * Guardrail notice (F51): mock_executable destination/transport checks prevent accidental
 * native fetch or live SmartUp requests and do not constitute a hardened JS security sandbox.
 * NOTE (F41 precision): Standard JSON.parse converts unquoted numbers into IEEE-754 floats;
 * only wire-quoted numeric strings preserve exact decimal digits and leading zeros here.
{warning_block}
 */
const BASE_URL = "{target_base_url}";
const ENDPOINT_PATH = "{op.path}";
const PROJECT_CODE = "{project_code}";
const PAGINATION_MODE{": string" if typescript else ""} = "{op.pagination.mode}";
const MAX_PAGE_LIMIT{": number | null" if typescript else ""} = {json.dumps(page_ceiling)};
const SUPPORTS_SHORT_COMPLETION = {supports_short_js};
const IS_GLOBAL_REFERENCE = {is_global_js};
const PRIMARY_COLLECTION_KEY = "{collection_key}";
const REQUIRED_ENVELOPE_KEYS{": string[]" if typescript else ""} = {env_keys};
const REQUIRED_FIELDS{": string[]" if typescript else ""} = {json.dumps(op.required_parameters)};
const ALLOWED_ROOT_KEYS{": string[]" if typescript else ""} = {allowed_roots};
{type_block}
export function redactSecretHeader(raw{str_t}){str_t} {{
  return raw.replace(/(basic|bearer)\\s+[A-Za-z0-9+/=._-]+/gi, "$1 [REDACTED]");
}}

export function createMockTransport({mock_fn_param}){mock_fn_ret} {{
  if (typeof handler !== "function") {{
    throw new Error("Mock handler must be a function");
  }}
  if (typeof globalThis.fetch === "function" && handler === globalThis.fetch) {{
    throw new Error("Native globalThis.fetch cannot be wrapped as a mock transport");
  }}
  if (String(handler).includes("[native code]")) {{
    throw new Error("Native fetch implementations cannot be wrapped as a mock transport");
  }}
  return Object.assign(handler, {{ isMockTransport: true{const_cast} }});
}}

export function parseNumericStringPreservingDigits(raw{unk_t}){sn_t} {{
  if (raw === null || raw === undefined || raw === "") return null;
  if (typeof raw === "number") {{
    throw new Error("Unquoted JS number already passed through lossy IEEE-754 parse");
  }}
  const text = String(raw).trim();
  if (!/^-?\\d+(?:\\.\\d+)?$/.test(text)) {{
    throw new Error("Invalid numeric string value");
  }}
  return text;
}}

export async function fetch{fn_cap}({sig}){ret} {{
  const {{
    filialId,
    payload,
    fetchImpl,
{future_auth_destruct}    allowedFilialIds,
    maxPages = 5,
    pageSize = 100,
    quotaFloor = 0,
  }} = params;
{live_guard_js}  if (BASE_URL.includes("smartup.online")) {{
    throw new Error("mock_executable template must not target real SmartUp hosts");
  }}
  if (typeof fetchImpl !== "function") {{
    throw new Error(
      "Live HTTP transport disabled in v0.4.0-alpha; pass createMockTransport(handler)."
    );
  }}
  if (typeof globalThis.fetch === "function" && fetchImpl === globalThis.fetch) {{
    throw new Error("Native globalThis.fetch is rejected by mock_executable template");
  }}
  if (String(fetchImpl).includes("[native code]")) {{
    throw new Error("Native fetch implementations are rejected by mock_executable template");
  }}
  if ({mock_flag_expr}) {{
    throw new Error("Mock transport contract required: pass createMockTransport(handler)");
  }}
  if (!BASE_URL.startsWith("https://")) throw new Error("HTTPS is required");
  if (!filialId || !filialId.trim()) throw new Error("filialId is required");
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {{
    throw new Error("Read payload object is required (missing and empty {{}} are distinct)");
  }}
  if (PAGINATION_MODE === "default-30-day-window" && Object.keys(payload).length === 0) {{
    throw new Error("Empty {{}} forbidden on default-30-day-window export");
  }}
  if (ALLOWED_ROOT_KEYS.length > 0) {{
    for (const k of Object.keys(payload)) {{
      if (!ALLOWED_ROOT_KEYS.includes(k)) throw new Error(`Unsupported request field: ${{k}}`);
    }}
  }}
  for (const reqField of REQUIRED_FIELDS) {{
    if (!(reqField in payload) || payload[reqField] === "" || payload[reqField] == null) {{
      throw new Error(`Missing required parameter: ${{reqField}}`);
    }}
  }}
  if (MAX_PAGE_LIMIT !== null && (pageSize <= 0 || pageSize > MAX_PAGE_LIMIT)) {{
    throw new Error(`pageSize must be 1..${{MAX_PAGE_LIMIT}}`);
  }}
  if (MAX_PAGE_LIMIT !== null && "limit" in payload && payload.limit != null) {{
    const limNum = Number(payload.limit);
    if (!Number.isInteger(limNum) || limNum <= 0 || limNum > MAX_PAGE_LIMIT) {{
      throw new Error(`limit must be an integer 1..${{MAX_PAGE_LIMIT}}`);
    }}
  }}

  const permitted = new Set(allowedFilialIds ?? [filialId]);
  const pages{pages_t} = [];
  const allRows{rows_t} = [];
  const seenCursors = new Set{set_str_t}();
  const seenRowSigs = new Set{set_str_t}();
  const duplicateRowKeys{str_arr_t} = [];

  let cursor = "0";
  let offset = Number(payload.offset ?? 0);
  let pageNumber = Number(payload.page_number ?? 1);
  let completed = false;
  let incompleteReason{sn_t} = null;

  for (let i = 0; i < maxPages; i += 1) {{
    const headers{headers_t} = {{
      "Content-Type": "application/json",
      Authorization: "Basic [MOCK_TRANSPORT_ONLY]",
      filial_id: filialId,
      project_code: PROJECT_CODE,
    }};
    const body = {{ ...payload }};
    if (PAGINATION_MODE === "cursor-headers") {{
      if (seenCursors.has(cursor)) {{
        incompleteReason = "cursor_cycle_detected";
        break;
      }}
      seenCursors.add(cursor);
      headers.cursor = cursor;
      headers.limit = String(Math.min(pageSize, MAX_PAGE_LIMIT ?? 1000));
    }} else if (PAGINATION_MODE === "offset-limit") {{
      body.offset = offset;
      body.limit = body.limit ?? Math.min(pageSize, MAX_PAGE_LIMIT ?? 100);
    }} else if (PAGINATION_MODE === "page-number") {{
      body.page_number = pageNumber;
    }}

    const res = await fetchImpl(`${{BASE_URL}}${{ENDPOINT_PATH}}`, {{
      method: "POST",
      headers,
      body: JSON.stringify(body),
      redirect: "error",
    }});
    if (res.status >= 300 && res.status < 400) {{
      throw new Error("Credential-bearing redirect rejected");
    }}
    if (res.status === 401 || res.status === 403) {{
      throw new Error(`Access denied: HTTP ${{res.status}}`);
    }}
    if (res.status === 429) {{
      incompleteReason = "rate_limited_429";
      break;
    }}
    if (!res.ok) throw new Error(`HTTP request halted with status ${{res.status}}`);

    const data = await res.json(){(" as SmartUpResponse") if typescript else ""};
    const hasAppErr =
      Boolean(data.error) ||
      (Boolean(data.error_code) && data.error_code !== "0") ||
      (Array.isArray(data.errors) && data.errors.length > 0);
    if (hasAppErr) throw new Error("SmartUp HTTP 200 application error detected");

    for (const envKey of REQUIRED_ENVELOPE_KEYS) {{
      if (!(envKey in data)) throw new Error(`Missing required envelope key: ${{envKey}}`);
    }}
    const rows = (data{rec_t})[PRIMARY_COLLECTION_KEY];
    if (!Array.isArray(rows)) {{
      throw new Error(`Response collection ${{PRIMARY_COLLECTION_KEY}} must be an array`);
    }}

    for (const row of rows) {{
      if (!row || typeof row !== "object" || Array.isArray(row)) {{
        throw new Error("Collection element must be an object");
      }}
      const rec = row{rec_t};
      if (!IS_GLOBAL_REFERENCE) {{
        const rf = rec.filial_id ?? rec.filial_code;
        if (rf !== undefined && rf !== null && !permitted.has(String(rf))) {{
          throw new Error("Organization scope mismatch in returned row");
        }}
      }}
      const sig = JSON.stringify(rec);
      if (seenRowSigs.has(sig)) duplicateRowKeys.push(sig);
      else seenRowSigs.add(sig);
      allRows.push(rec);
    }}
    pages.push(data);

    if (data.limits && String(data.limits.has_limit ?? "").toUpperCase() === "Y") {{
      const leftRaw = data.limits.left_limit_quant;
      if (leftRaw === undefined || leftRaw === null || leftRaw === "") {{
        incompleteReason = "unknown_quota_state";
        break;
      }}
      if (Number(leftRaw) <= quotaFloor) {{
        incompleteReason = "quota_floor_reached";
        break;
      }}
    }}

    if (PAGINATION_MODE === "cursor-headers") {{
      const nextCursor = String(data.meta?.next_cursor ?? "-1");
      if (!nextCursor || nextCursor === "-1") {{
        completed = true;
        break;
      }}
      if (seenCursors.has(nextCursor)) {{
        incompleteReason = "cursor_cycle_detected";
        break;
      }}
      cursor = nextCursor;
    }} else if (PAGINATION_MODE === "offset-limit") {{
      const lim = Number(body.limit ?? 10);
      if (SUPPORTS_SHORT_COMPLETION && rows.length < lim) {{
        completed = true;
        break;
      }}
      offset += lim;
    }} else if (PAGINATION_MODE === "page-number") {{
      if (rows.length === 0) {{
        completed = true;
        break;
      }}
      pageNumber += 1;
    }} else {{
      completed = true;
      break;
    }}

    if (i === maxPages - 1) incompleteReason = "max_pages_budget_reached";
  }}

  return {{
    operationId: "{op.id}",
    completed,
    incompleteReason,
    pages,
    rows: allRows,
    duplicateRowKeys,
  }};
}}
'''


def _render_curl(
    op: OperationSpec,
    *,
    category: TemplateCategory,
    shell_target: ShellTarget,
    project_code: str,
    sample_payload: Any,
    warnings: tuple[str, ...],
) -> str:
    payload_json = json.dumps(sample_payload, indent=2, ensure_ascii=False)
    warn_lines = "\n".join(f"# {w}" for w in warnings)

    if op.risk != OperationRisk.READ:
        return (
            f"{warn_lines}\n"
            "# WRITE EXECUTION DISABLED: inspect validated JSON payload; do NOT POST blindly.\n"
            f"cat <<'EOF'\n{payload_json}\nEOF\n"
        )

    if category == "educational":
        ref_url = f"{DEFAULT_BASE_URL}{op.path}"
        return (
            f"{warn_lines}\n"
            "# EDUCATIONAL EXAMPLE ONLY (NON-EXECUTABLE — F48).\n"
            "# Do NOT execute directly against SmartUp without an authorized Phase 2+ SDK.\n"
            f"# Target specification: POST {ref_url}\n"
            f"# Headers: Content-Type: application/json | filial_id: <YOUR_FILIAL_ID> "
            f"| project_code: {project_code}\n"
            "# Authorization: Basic <PROVIDED_VIA_SECURE_SECRET_STORE>\n"
            "cat <<'SMARTUP_EDUCATIONAL_SPEC'\n"
            f"{payload_json}\n"
            "SMARTUP_EDUCATIONAL_SPEC\n"
        )

    if category == "future_authorized":
        if shell_target == "powershell":
            return (
                f"{warn_lines}\n"
                "# NON-EXECUTABLE STUB (F48): future_authorized cURL requires Phase 2+ "
                "LiveAuthorizationBoundary.\n"
                'throw "Live cURL execution to https://app-api.smartup.online is disabled in '
                'v0.4.0-alpha."\n'
            )
        return (
            f"{warn_lines}\n"
            "# NON-EXECUTABLE STUB (F48): future_authorized cURL requires Phase 2+ "
            "LiveAuthorizationBoundary.\n"
            'echo "Blocked: live cURL execution to https://app-api.smartup.online is disabled '
            'in v0.4.0-alpha." >&2\n'
            "exit 1\n"
        )

    # category == "mock_executable": isolated local loopback test harness ONLY; never targets
    # app-api.smartup.online, never loads --config/.curlrc, and bans redirects and -k/--insecure.
    mock_url = f"http://127.0.0.1:18080{op.path}"
    if not mock_url.startswith("http://127.0.0.1:"):
        raise ValueError("mock_executable cURL target must be isolated loopback http://127.0.0.1")

    if shell_target == "powershell":
        q_url = _powershell_single_quote(mock_url)
        q_pc = _powershell_single_quote(f"project_code: {project_code}")
        cursor_hdr = (
            "  -H 'cursor: 0' `\n  -H 'limit: 10' `\n"
            if op.pagination.mode == "cursor-headers"
            else ""
        )
        return (
            f"{warn_lines}\n"
            "# MOCK HARNESS ONLY (F48): targets isolated loopback mock server, not SmartUp.\n"
            "# -q disables .curlrc; --config/redirects/insecure TLS/real credentials are omitted.\n"
            "# PowerShell single-quoted literals preserve $export/$import/$list verbatim.\n"
            f"$payload = @'\n{payload_json}\n'@\n"
            "curl.exe -q --fail-with-body --show-error --silent `\n"
            "  --proto '=http' --max-redirs 0 `\n"
            "  --connect-timeout 5 --max-time 15 `\n"
            "  -X POST `\n"
            "  -H 'Content-Type: application/json' `\n"
            "  -H 'Authorization: Basic [MOCK_HARNESS_ONLY]' `\n"
            "  -H 'filial_id: <SYNTHETIC_FILIAL_ID>' `\n"
            f"  -H {q_pc} `\n"
            f"{cursor_hdr}"
            "  --data-raw $payload `\n"
            f"  {q_url}\n"
        )

    q_url = _posix_single_quote(mock_url)
    q_ct = _posix_single_quote("Content-Type: application/json")
    q_auth = _posix_single_quote("Authorization: Basic [MOCK_HARNESS_ONLY]")
    q_fil = _posix_single_quote("filial_id: <SYNTHETIC_FILIAL_ID>")
    q_pc = _posix_single_quote(f"project_code: {project_code}")
    q_body = _posix_single_quote(payload_json)
    extra = (
        f"  -H {_posix_single_quote('cursor: 0')} \\\n"
        f"  -H {_posix_single_quote('limit: 10')} \\\n"
        if op.pagination.mode == "cursor-headers"
        else ""
    )
    return (
        f"{warn_lines}\n"
        "# MOCK HARNESS ONLY (F48): targets isolated loopback mock server, not SmartUp.\n"
        "# -q disables .curlrc; --config/redirects/insecure TLS/real credentials are omitted.\n"
        "# POSIX/Bash single-quoted args keep $export/$import/$list and UTF-8 bytes literal.\n"
        "curl -q --fail-with-body --show-error --silent \\\n"
        "  --proto '=http' --max-redirs 0 \\\n"
        "  --connect-timeout 5 --max-time 15 \\\n"
        "  -X POST \\\n"
        f"  -H {q_ct} \\\n"
        f"  -H {q_auth} \\\n"
        f"  -H {q_fil} \\\n"
        f"  -H {q_pc} \\\n"
        f"{extra}"
        f"  --data-raw {q_body} \\\n"
        f"  {q_url}\n"
    )


def generate_code(
    catalog: CatalogDocument,
    operation_id: str,
    language: Language,
    *,
    category: TemplateCategory = "mock_executable",
    shell_target: ShellTarget = "bash",
    payload_override: Any = None,
) -> GeneratedCodeArtifact:
    """Generate safe, operation-specific offline integration code for one SmartUp op."""
    if language not in SUPPORTED_LANGUAGES:
        raise ValueError(f"Unsupported language '{language}'; expected {SUPPORTED_LANGUAGES}")
    if category not in SUPPORTED_CATEGORIES:
        raise ValueError(f"Unsupported category '{category}'; expected {SUPPORTED_CATEGORIES}")
    if shell_target not in SUPPORTED_SHELLS:
        raise ValueError(f"Unsupported shell_target '{shell_target}'; expected {SUPPORTED_SHELLS}")

    op = next((o for o in catalog.operations if o.id == operation_id), None)
    if op is None:
        raise KeyError(f"Unknown SmartUp operation: {operation_id}")
    if op.verification_status.value == "unsupported":
        raise ValueError(
            f"Operation '{operation_id}' is unsupported and blocked from code generation."
        )

    project_code = resolve_project_code(op)
    warnings = _build_warnings(op, category)
    sample_payload = (
        payload_override if payload_override is not None else _sanitized_sample_payload(op)
    )
    sample_payload_json = json.dumps(sample_payload, indent=2, ensure_ascii=False)

    if language == "python":
        code = _render_python(
            op,
            category=category,
            project_code=project_code,
            sample_payload_json=sample_payload_json,
            warnings=warnings,
        )
    elif language == "javascript":
        code = _render_js_or_ts(
            op,
            typescript=False,
            category=category,
            project_code=project_code,
            sample_payload_json=sample_payload_json,
            warnings=warnings,
        )
    elif language == "typescript":
        code = _render_js_or_ts(
            op,
            typescript=True,
            category=category,
            project_code=project_code,
            sample_payload_json=sample_payload_json,
            warnings=warnings,
        )
    else:
        code = _render_curl(
            op,
            category=category,
            shell_target=shell_target,
            project_code=project_code,
            sample_payload=sample_payload,
            warnings=warnings,
        )

    return GeneratedCodeArtifact(
        operation_id=op.id,
        language=language,
        template_category=category,
        shell_target=shell_target if language == "curl" else None,
        risk=op.risk.value,
        api_version=op.api_version.value,
        pagination_mode=op.pagination.mode,
        write_execution_disabled=op.risk != OperationRisk.READ,
        live_transport_blocked=(category != "future_authorized"),
        warnings=warnings,
        code=code,
    )
