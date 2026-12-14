"""Source-verified catalog reconciliation & canonical evidence ingestion tool (F23-F26, F29).

Reads reacquired official documentation JSON from gitignored `raw_captures/official_docs/en.json`
and sanitized capture reports from gitignored `captures/` to produce:
- Source-reconciled `catalog/catalog.json` (preserving exact tree nesting and explicit unknowns)
- Canonical `catalog/verification_evidence.json` (distinguishing integrity vs authenticity)
- Complete 97+1 machine-readable `catalog/coverage_matrix.json`
- Updated `catalog/read_verification_matrix.json` with Section 6 safe test plans for all 46 ops

Never reads credentials, never accesses live endpoints, and never writes raw tenant data.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from smartup.contracts import validate_request_contract, validate_response_contract
from smartup.evidence import ingest_captures_evidence
from smartup.models import CatalogDocument, FieldSummary, OperationSpec, WireTypeSpec
from smartup.read_verifier import (
    BOUNDED_PROBE_REGISTRY,
    VerificationOutcome,
    classify_org_scope_model,
)

ROOT = Path(__file__).resolve().parents[1]
PORTAL_JSON = ROOT / "raw_captures" / "official_docs" / "en.json"
CAPTURES_DIR = ROOT / "captures"
CATALOG_PATH = ROOT / "catalog" / "catalog.json"
EVIDENCE_PATH = ROOT / "catalog" / "verification_evidence.json"
COVERAGE_PATH = ROOT / "catalog" / "coverage_matrix.json"
READ_MATRIX_PATH = ROOT / "catalog" / "read_verification_matrix.json"

_DATE_VALUE_RES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}:\d{2}\.\d+$"), "date(dd.mm.yyyy hh24:mi:ss.ff)"),
    (re.compile(r"^\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}:\d{2}$"), "date(dd.mm.yyyy hh24:mi:ss)"),
    (re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}"), "date(yyyy-mm-ddThh24:mi:ss)"),
    (re.compile(r"^\d{2}/\d{2}/\d{4}$"), "date(dd/mm/yyyy)"),
    (re.compile(r"^\d{2}\.\d{2}\.\d{4}$"), "date(dd.mm.yyyy)"),
]

_OBSERVED_V2_EXPORT_COUNT_STRING = frozenset({"price_type", "equipment_balance_export"})
_LIMITS_COUNTER_KEYS = frozenset(
    {"limit_quant", "object_count", "day_range_limit", "request_quant", "left_limit_quant"}
)
_ENUM_RE = re.compile(r"\(([A-Za-z0-9#]+\s*-\s*[^,);]+(?:,\s*[A-Za-z0-9#]+\s*-\s*[^,);]+)+)\)")


def _strip_html(text: str | None) -> str:
    if not text:
        return ""
    cleaned = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", cleaned).strip()


def _normalize_doc_type(raw_type: str | None, example_val: Any = None) -> str:
    if not raw_type:
        if isinstance(example_val, bool):
            return "boolean"
        if isinstance(example_val, int):
            return "number"
        if isinstance(example_val, float):
            return "number"
        if isinstance(example_val, dict):
            return "object"
        if isinstance(example_val, list):
            return "array"
        return "string"
    t = raw_type.strip().lower()
    if t.startswith("date"):
        if "dd.mm.yyyy hh24:mi:ss.ff" in t:
            return "date(dd.mm.yyyy hh24:mi:ss.ff)"
        if "dd.mm.yyyy hh24:mi:ss" in t:
            return "date(dd.mm.yyyy hh24:mi:ss)"
        if "yyyy-mm-ddthh24:mi:ss" in t or "yyyy-mm-dd" in t:
            return "date(yyyy-mm-ddThh24:mi:ss)"
        if "dd/mm/yyyy" in t:
            return "date(dd/mm/yyyy)"
        if "dd.mm.yyyy" in t:
            return "date(dd.mm.yyyy)"
        if "datetime" in t:
            return "datetime"
        return "date"
    if t.startswith("string("):
        return t
    if t in ("string", "number", "integer", "decimal", "boolean", "object", "array"):
        return t
    if "array" in t:
        return "array"
    return "string"


def _infer_business_type(name: str, ftype: str) -> str:
    lower = name.lower()
    if ftype in ("object", "array", "boolean"):
        return ftype
    if ftype.startswith("date(") or ftype in ("date", "datetime"):
        return "datetime" if ("hh24" in ftype or ftype == "datetime") else "date"
    if lower == "code" or lower.endswith(("_id", "_code", "_ids", "_codes")) or "barcode" in lower:
        return "identifier_string"
    if any(
        tok in lower
        for tok in ("amount", "price", "sum", "quant", "percent", "margin", "weight", "volume")
    ):
        return "decimal"
    if ftype in ("number", "integer") or lower in ("count", "next_cursor", "page_number"):
        return "integer"
    return "text"


def _extract_enums(desc: str) -> list[str] | None:
    codes: list[str] = []
    for m in _ENUM_RE.finditer(desc):
        for part in m.group(1).split(","):
            if "-" in part:
                code = part.split("-", 1)[0].strip()
                if (
                    code
                    and len(code) <= 8
                    and re.fullmatch(r"[A-Za-z0-9#]+", code)
                    and code not in codes
                ):
                    codes.append(code)
    return codes if len(codes) >= 2 else None


def _collect_example_paths(example: Any, prefix: str = "") -> tuple[set[str], set[str]]:
    """Return (dict_container_paths, all_paths) present in an official JSON example."""
    dict_containers: set[str] = set()
    all_paths: set[str] = set()
    if isinstance(example, dict):
        if prefix:
            dict_containers.add(prefix)
        for key, val in example.items():
            path = f"{prefix}.{key}" if prefix else key
            all_paths.add(path)
            if isinstance(val, dict):
                sub_dicts, sub_all = _collect_example_paths(val, path)
                dict_containers |= sub_dicts
                all_paths |= sub_all
            elif isinstance(val, list):
                for elem in val:
                    if isinstance(elem, dict):
                        dict_containers.add(path)
                        sub_dicts, sub_all = _collect_example_paths(elem, path)
                        dict_containers |= sub_dicts
                        all_paths |= sub_all
    elif isinstance(example, list):
        for elem in example:
            if isinstance(elem, dict):
                sub_dicts, sub_all = _collect_example_paths(elem, prefix)
                dict_containers |= sub_dicts
                all_paths |= sub_all
    return dict_containers, all_paths


def _extract_section_params(
    ep: dict[str, Any],
    target_kind: str,
    example_payload: Any = None,
) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    """Extract parameter rows keyed by example-grounded dotted path + leaf index (F37)."""
    exact: dict[str, dict[str, Any]] = {}
    by_leaf: dict[str, list[dict[str, Any]]] = {}
    dict_containers, all_ex_paths = _collect_example_paths(example_payload)
    top_level_keys = set(example_payload.keys()) if isinstance(example_payload, dict) else set()

    for sec in ep.get("sections", []):
        title = (sec.get("title") or "").lower()
        if target_kind == "request" and "request parameter" not in title:
            continue
        if target_kind == "response" and "response parameter" not in title:
            continue
        ignored_next = False
        for blk in sec.get("blocks", []):
            if blk.get("t") == "p":
                txt = _strip_html(blk.get("h")).lower()
                ignored_next = "not read by the service" in txt
                continue
            if blk.get("t") != "params":
                continue

            scope_stack: list[str] = []
            for row in blk.get("rows", []):
                raw_name = str(row.get("name", "")).strip()
                if not raw_name:
                    continue
                cleaned_name = raw_name.rstrip("*").strip()
                norm_name = re.sub(r"\[\]", "", cleaned_name)
                row_type = row.get("type")
                raw_desc = _strip_html(row.get("h"))
                enums = _extract_enums(raw_desc) if raw_desc else None

                resolved_name = norm_name
                if "." in norm_name:
                    # Qualify sub-array syntax (e.g. groups[].group_id -> inventory.groups.group_id)
                    # only when an active enclosing ancestor owns that exact example path.
                    matched = None
                    for depth in range(len(scope_stack), 0, -1):
                        pref = ".".join(scope_stack[:depth])
                        cand = f"{pref}.{norm_name}"
                        if cand in all_ex_paths:
                            matched = cand
                            break
                    if matched is not None:
                        resolved_name = matched
                elif row_type in ("array", "object"):
                    # Resolve container row against its deepest valid ancestor in the example.
                    for depth in range(len(scope_stack), -1, -1):
                        pref = ".".join(scope_stack[:depth])
                        cand = f"{pref}.{norm_name}" if pref else norm_name
                        if cand in all_ex_paths:
                            resolved_name = cand
                            if cand in dict_containers:
                                scope_stack = [*scope_stack[:depth], norm_name]
                            elif depth == 0:
                                scope_stack = []
                            break
                elif scope_stack:
                    # If this scalar exists directly at root level in a dict request filter
                    # (e.g., sibling 'filial_code' right after 'filial_codes' array), stay at root.
                    if (
                        target_kind == "request"
                        and norm_name in top_level_keys
                        and len(scope_stack) == 1
                    ):
                        scope_stack = []
                        resolved_name = norm_name
                    else:
                        # Resolve scalar row relative to active container stack ancestors.
                        for depth in range(len(scope_stack), 0, -1):
                            pref = ".".join(scope_stack[:depth])
                            cand = f"{pref}.{norm_name}"
                            if cand in all_ex_paths:
                                resolved_name = cand
                                break

                entry = {
                    "raw_name": resolved_name,
                    "type": row_type,
                    "req": row.get("req"),
                    "enums": enums,
                    "ignored_by_server": ignored_next,
                }
                exact[resolved_name] = entry
                leaf = resolved_name.split(".")[-1]
                by_leaf.setdefault(leaf, []).append(entry)
    return exact, by_leaf


def _original_technical_note(
    param_info: dict[str, Any] | None,
    *,
    is_request: bool,
    provenance: str,
) -> str | None:
    """Build original technical contract note without redistributing vendor prose (F37)."""
    parts: list[str] = []
    if provenance == "ambiguous_leaf_match_uncertain":
        parts.append("Ambiguous parameter-table match; semantics marked uncertain.")
    if param_info:
        if is_request and param_info.get("ignored_by_server"):
            parts.append("Documented as ignored by server in request body.")
        enums = param_info.get("enums")
        if enums:
            parts.append("Documented enum codes: " + ", ".join(enums) + ".")
    return " ".join(parts) if parts else None


def _req_str(
    raw_req: str | None,
    *,
    is_request: bool,
    is_envelope_root: bool,
    name: str,
    example_present: bool,
) -> str:
    if is_request:
        if raw_req == "yes":
            return "required"
        if raw_req == "cond":
            return "conditional"
        if raw_req == "no":
            return "optional"
        return "unknown"
    # Response side: official tables omit req; never fabricate optional for unknown row fields.
    if is_envelope_root:
        if name in ("data", "meta", "limits", "metadata"):
            return "required"
        if name in ("successes", "errors", "count"):
            return "required" if example_present else "optional"
        return "required" if example_present else "optional"
    return "unknown"


def _resolve_param_row(
    name: str,
    dotted: str,
    exact_map: dict[str, dict[str, Any]],
    leaf_index: dict[str, list[dict[str, Any]]],
    unknown_notes: list[str],
) -> tuple[dict[str, Any] | None, str, str]:
    """Resolve parameter metadata unambiguously without leaf collision false positives (F37)."""
    if dotted in exact_map:
        return exact_map[dotted], "official_table_and_example", "source_verified"

    cands = leaf_index.get(name, [])
    if len(cands) == 1:
        only = cands[0]
        raw_name = only["raw_name"]
        if raw_name == dotted or dotted.endswith(f".{raw_name}"):
            return only, "official_table_and_example", "source_verified"
        if "." not in raw_name and "." in dotted:
            # Flat table row matching a nested field without explicit parent path -> uncertain
            unknown_notes.append(
                f"{dotted}: nested field matches unprefixed table row '{raw_name}' "
                "by leaf only; marked uncertain"
            )
            return None, "ambiguous_leaf_match_uncertain", "uncertain"
        unknown_notes.append(
            f"{dotted}: nested field parent differs from table row '{raw_name}'; marked uncertain"
        )
        return None, "ambiguous_leaf_match_uncertain", "uncertain"

    if len(cands) > 1:
        cand_names = [c["raw_name"] for c in cands]
        unknown_notes.append(
            f"{dotted}: ambiguous leaf '{name}' matches rows {cand_names}; marked uncertain"
        )
        return None, "ambiguous_leaf_match_uncertain", "uncertain"

    if name not in ("limits", "successes", "errors", "(root)"):
        unknown_notes.append(f"{dotted}: present in official example without parameter-table row")
    return None, "official_example_only", "example_verified"


def _build_field_from_example(
    name: str,
    val: Any,
    exact_map: dict[str, dict[str, Any]],
    leaf_index: dict[str, list[dict[str, Any]]],
    *,
    op: OperationSpec,
    is_request: bool,
    path_prefix: str,
    unknown_notes: list[str],
    is_top_level: bool = False,
) -> FieldSummary:
    dotted = f"{path_prefix}.{name}" if path_prefix else name
    param_info, provenance, confidence = _resolve_param_row(
        name, dotted, exact_map, leaf_index, unknown_notes
    )

    raw_type = param_info["type"] if param_info else None
    raw_req = param_info.get("req") if param_info else None
    ignored = bool(param_info.get("ignored_by_server")) if param_info else None
    note_txt = _original_technical_note(param_info, is_request=is_request, provenance=provenance)

    if isinstance(val, dict):
        children = [
            _build_field_from_example(
                k,
                v,
                exact_map,
                leaf_index,
                op=op,
                is_request=is_request,
                path_prefix="" if name == "(root)" else dotted,
                unknown_notes=unknown_notes,
                is_top_level=False,
            )
            for k, v in val.items()
        ]
        req = _req_str(
            raw_req,
            is_request=is_request,
            is_envelope_root=is_top_level,
            name=name,
            example_present=True,
        )
        miss_beh = "reject_request" if req == "required" and is_request else "unknown"
        return FieldSummary(
            name=name,
            type="object",
            required=req,
            presence=req,
            nullable=False if is_top_level else None,
            missing_field_behavior=miss_beh,
            provenance=provenance,
            verification_confidence=confidence,
            ignored_by_server=ignored if is_request and ignored else None,
            children=children,
            notes=note_txt,
        )

    if isinstance(val, list):
        req = _req_str(
            raw_req,
            is_request=is_request,
            is_envelope_root=is_top_level,
            name=name,
            example_present=True,
        )
        children_list: list[FieldSummary] | None = None
        items_spec: FieldSummary | None = None
        if val and isinstance(val[0], dict):
            # Merge keys across all example rows if multiple rows exist
            merged: dict[str, Any] = {}
            all_vals: dict[str, list[Any]] = {}
            for elem in val:
                if isinstance(elem, dict):
                    for ek, ev in elem.items():
                        merged.setdefault(ek, ev)
                        all_vals.setdefault(ek, []).append(ev)
            children_list = []
            for ek, ev in merged.items():
                child_fs = _build_field_from_example(
                    ek,
                    ev,
                    exact_map,
                    leaf_index,
                    op=op,
                    is_request=is_request,
                    path_prefix="" if name == "(root)" else dotted,
                    unknown_notes=unknown_notes,
                    is_top_level=False,
                )
                vals_seen = all_vals.get(ek, [])
                has_empty = any(vv == "" for vv in vals_seen)
                has_num_str = any(
                    isinstance(vv, str) and re.fullmatch(r"-?\d+(?:\.\d+)?", vv.strip())
                    for vv in vals_seen
                )
                if child_fs.wire_spec is not None and child_fs.type in (
                    "number",
                    "integer",
                    "decimal",
                ):
                    new_variants = list(child_fs.wire_spec.supported_wire_variants)
                    if has_num_str and "numeric_string" not in new_variants:
                        new_variants.append("numeric_string")
                    if has_empty and "empty_string" not in new_variants:
                        new_variants.append("empty_string")
                    variants_changed = new_variants != list(
                        child_fs.wire_spec.supported_wire_variants
                    )
                    if variants_changed or has_empty:
                        empty_acc = True if has_empty else child_fs.empty_string_accepted
                        src_note = "official_portal_21.09.2026_multi_row_example"
                        child_fs = child_fs.model_copy(
                            update={
                                "empty_string_accepted": empty_acc,
                                "wire_spec": child_fs.wire_spec.model_copy(
                                    update={
                                        "supported_wire_variants": new_variants,
                                        "evidence_source": src_note,
                                    }
                                ),
                            }
                        )
                elif has_empty and child_fs.empty_string_accepted != True:  # noqa: E712
                    child_fs = child_fs.model_copy(update={"empty_string_accepted": True})
                children_list.append(child_fs)
        elif val:
            first = val[0]
            item_type = _normalize_doc_type(None, first)
            is_num_lit = isinstance(first, str) and bool(re.fullmatch(r"-?\d+(?:\.\d+)?", first))
            if is_num_lit and op.api_version.value == "v2-list":
                item_type = "numeric_string"
            items_spec = FieldSummary(
                name=f"{name}_item",
                type=item_type,
                required="required" if is_request and req == "required" else "unknown",
                presence="required" if is_request and req == "required" else "unknown",
                provenance=provenance,
                verification_confidence=confidence,
            )
        miss_arr = "reject_request" if req == "required" and is_request else "unknown"
        return FieldSummary(
            name=name,
            type="array",
            required=req,
            presence=req,
            nullable=False if (req == "required" or is_top_level) else None,
            missing_field_behavior=miss_arr,
            provenance=provenance,
            verification_confidence=confidence,
            ignored_by_server=ignored if is_request and ignored else None,
            children=children_list,
            items=items_spec,
            notes=note_txt,
        )

    # Scalar field
    doc_type = _normalize_doc_type(raw_type, val)
    req = _req_str(
        raw_req,
        is_request=is_request,
        is_envelope_root=is_top_level,
        name=name,
        example_present=True,
    )
    if isinstance(val, str):
        for pat, dfmt in _DATE_VALUE_RES:
            if pat.fullmatch(val):
                if doc_type in ("date", "datetime", "string"):
                    doc_type = dfmt
                elif doc_type == "date(dd.mm.yyyy hh24:mi:ss)" and dfmt == "date(dd.mm.yyyy)":
                    unknown_notes.append(
                        f"{dotted}: param table says {doc_type} while example uses {dfmt}"
                    )
                    doc_type = "date"
                break

    wire_type = doc_type
    wire_spec: WireTypeSpec | None = None
    biz_type = _infer_business_type(name, doc_type)
    is_v2_list_resp = (not is_request) and op.api_version.value == "v2-list"
    is_limits_counter = (
        (not is_request) and path_prefix.endswith("limits") and name in _LIMITS_COUNTER_KEYS
    )
    is_observed_v2_export_count = (
        (not is_request) and op.id in _OBSERVED_V2_EXPORT_COUNT_STRING and name == "count"
    )

    if is_limits_counter:
        wire_type = "number"
        wire_spec = WireTypeSpec(
            documented_type="number/string",
            observed_wire_type="numeric_string_or_empty_string",
            supported_wire_variants=["number", "numeric_string", "empty_string"],
            normalized_business_type="integer",
            evidence_source="official_portal_21.09.2026_guide_limits_and_live_captures",
        )
    elif is_v2_list_resp and (
        doc_type in ("number", "integer", "decimal")
        or (isinstance(val, str) and bool(re.fullmatch(r"-?\d+(?:\.\d+)?", val)))
    ):
        wire_type = "numeric_string"
        wire_spec = WireTypeSpec(
            documented_type=doc_type if doc_type in ("number", "integer", "decimal") else "number",
            observed_wire_type="numeric_string",
            supported_wire_variants=["numeric_string"],
            normalized_business_type=biz_type,
            precision="decimal" if biz_type == "decimal" else None,
            evidence_source="official_portal_21.09.2026_behavior_note",
        )
    elif is_observed_v2_export_count:
        wire_type = "number"
        wire_spec = WireTypeSpec(
            documented_type="number",
            observed_wire_type="numeric_string",
            supported_wire_variants=["number", "numeric_string"],
            normalized_business_type="integer",
            evidence_source="official_portal_21.09.2026_and_live_capture",
        )
    elif doc_type in ("number", "integer", "decimal"):
        wire_spec = WireTypeSpec(
            documented_type=doc_type,
            observed_wire_type=(
                "numeric_string"
                if isinstance(val, str) and re.fullmatch(r"-?\d+(?:\.\d+)?", val.strip())
                else None
            ),
            supported_wire_variants=(
                [doc_type, "numeric_string"]
                if isinstance(val, str) and re.fullmatch(r"-?\d+(?:\.\d+)?", val.strip())
                else [doc_type]
            ),
            normalized_business_type=biz_type,
            precision="decimal" if biz_type == "decimal" else None,
            evidence_source=(
                "official_portal_21.09.2026_example_string_variant"
                if isinstance(val, str) and re.fullmatch(r"-?\d+(?:\.\d+)?", val.strip())
                else "official_portal_21.09.2026"
            ),
        )

    empty_ok: bool | str
    if is_limits_counter or val == "":
        empty_ok = True
    elif req == "required" and doc_type.startswith("string"):
        empty_ok = False
    else:
        empty_ok = "unknown"

    nullable_val: bool | None
    nullable_val = False if req == "required" or is_limits_counter else None

    enums = param_info.get("enums") if param_info else None

    return FieldSummary(
        name=name,
        type=wire_type,
        required=req,
        presence=req,
        nullable=nullable_val,
        empty_string_accepted=empty_ok,
        missing_field_behavior="reject_request" if req == "required" and is_request else "unknown",
        provenance=provenance,
        verification_confidence=confidence,
        ignored_by_server=ignored if is_request and ignored else None,
        wire_spec=wire_spec,
        enum=enums,
        precision="decimal" if biz_type == "decimal" else None,
        notes=note_txt,
    )


def _reconcile_operation(op: OperationSpec, ep: dict[str, Any]) -> OperationSpec:
    ex_req = json.loads(ep["examples"]["request"]["text"])
    ex_resp = json.loads(ep["examples"]["response"][0]["text"])

    req_exact, req_leaf = _extract_section_params(ep, "request", ex_req)
    resp_exact, resp_leaf = _extract_section_params(ep, "response", ex_resp)

    req_unknowns: list[str] = []
    resp_unknowns: list[str] = []

    if isinstance(ex_req, list):
        req_fields = [
            _build_field_from_example(
                "(root)",
                ex_req,
                req_exact,
                req_leaf,
                op=op,
                is_request=True,
                path_prefix="",
                unknown_notes=req_unknowns,
                is_top_level=True,
            )
        ]
        root_keys: list[str] = []
    else:
        req_fields = [
            _build_field_from_example(
                k,
                v,
                req_exact,
                req_leaf,
                op=op,
                is_request=True,
                path_prefix="",
                unknown_notes=req_unknowns,
                is_top_level=True,
            )
            for k, v in ex_req.items()
        ]
        # Append documented top-level request params missing from official example
        seen_names = {f.name for f in req_fields}
        ex_req_flat = set(seen_names)
        for f in req_fields:
            if f.children:
                ex_req_flat.update(c.name for c in f.children)
        for p_name, p_info in req_exact.items():
            if "." in p_name or p_name in ex_req_flat or p_name in seen_names:
                continue
            doc_t = _normalize_doc_type(p_info["type"])
            req_val = _req_str(
                p_info.get("req"),
                is_request=True,
                is_envelope_root=True,
                name=p_name,
                example_present=False,
            )
            miss_top = (
                "ignored_by_server"
                if p_info.get("ignored_by_server")
                else ("reject_request" if req_val == "required" else "unknown")
            )
            req_fields.append(
                FieldSummary(
                    name=p_name,
                    type=doc_t,
                    required=req_val,
                    presence=req_val,
                    nullable=False if req_val == "required" else None,
                    empty_string_accepted=False if req_val == "required" else "unknown",
                    missing_field_behavior=miss_top,
                    provenance="official_table_only",
                    verification_confidence="source_verified",
                    ignored_by_server=True if p_info.get("ignored_by_server") else None,
                    enum=p_info.get("enums"),
                    notes=_original_technical_note(
                        p_info, is_request=True, provenance="official_table_only"
                    ),
                )
            )
            seen_names.add(p_name)
        root_keys = [f.name for f in req_fields if not f.ignored_by_server] if req_fields else []
        # Keep top-level envelope strict on array-root imports
        if isinstance(ex_req, dict) and len(ex_req) <= 3:
            arr_roots = [k for k, v in ex_req.items() if isinstance(v, list)]
            if arr_roots and len(ex_req) == 1:
                root_keys = list(ex_req.keys())

    resp_fields = [
        _build_field_from_example(
            k,
            v,
            resp_exact,
            resp_leaf,
            op=op,
            is_request=False,
            path_prefix="",
            unknown_notes=resp_unknowns,
            is_top_level=True,
        )
        for k, v in ex_resp.items()
    ]

    envelope_keys = list(ex_resp.keys()) if isinstance(ex_resp, dict) else []
    has_limits = "limits" in envelope_keys
    pk: str | None = None
    if isinstance(ex_resp, dict):
        for candidate in envelope_keys:
            if candidate not in ("limits", "meta", "metadata", "count", "errors") and isinstance(
                ex_resp[candidate], list
            ):
                pk = candidate
                break
        if pk is None and "successes" in envelope_keys:
            pk = "successes"

    req_summary = op.request_schema.model_copy(
        update={
            "root_keys": root_keys,
            "fields": req_fields,
            "unknown_semantics_notes": req_unknowns[:25] or None,
        }
    )
    resp_summary = op.response_schema.model_copy(
        update={
            "envelope_keys": envelope_keys,
            "primary_collection_key": pk,
            "has_limits_object": has_limits,
            "fields": resp_fields,
            "unknown_semantics_notes": resp_unknowns[:25] or None,
        }
    )

    req_params = [f.name for f in req_fields if f.required == "required"]
    opt_params = [
        f.name for f in req_fields if f.required != "required" and not f.ignored_by_server
    ]

    # Sync evidence_sources origin_badge accurately
    new_sources = []
    origin_badge = ep.get("origin") or "undocumented"
    for src in op.evidence_sources:
        if src.source_kind.value == "official-documentation":
            new_sources.append(src.model_copy(update={"origin_badge": origin_badge}))
        else:
            new_sources.append(src)

    return op.model_copy(
        update={
            "request_schema": req_summary,
            "response_schema": resp_summary,
            "required_parameters": req_params,
            "optional_parameters": opt_params,
            "synthetic_request_example": ex_req,
            "synthetic_response_example": ex_resp,
            "evidence_sources": new_sources,
            "official_origin_badge": origin_badge,
            "enabled": False,
        }
    )


def _count_fields(fields: list[FieldSummary]) -> tuple[int, int]:
    total = 0
    unknown_req = 0
    for f in fields:
        total += 1
        if f.required == "unknown":
            unknown_req += 1
        if f.children:
            ct, cu = _count_fields(f.children)
            total += ct
            unknown_req += cu
        if f.items and f.items.children:
            it, iu = _count_fields(f.items.children)
            total += it
            unknown_req += iu
    return total, unknown_req


def _build_safe_test_plan(
    op_id: str, status: str, err_cls: str, op: OperationSpec
) -> dict[str, Any]:
    probe = BOUNDED_PROBE_REGISTRY.get(op_id)
    if status == VerificationOutcome.PASSED.value:
        return {
            "category": "row_sample_verified_pending_org_clearance",
            "bounded_mode": probe.mode if probe else "none",
            "required_test_data": "Already observed >=1 row in Phase 0.2.1.",
            "operator_instructions": (
                "Await F21 org-isolation clearance before any re-run; "
                "verify wire types vs official spec."
            ),
        }
    if err_cls == "probe_blocked":
        req_inputs = list(probe.required_inputs) if probe else []
        return {
            "category": "pre_transport_blocked_missing_inputs",
            "bounded_mode": probe.mode if probe else "blocked",
            "required_inputs": req_inputs,
            "how_to_obtain_inputs": (
                f"Export an authorized reference record or parent ID ({', '.join(req_inputs)}) "
                "from the test org's companion list/export endpoint or SmartUp UI; never guess IDs."
            ),
            "operator_instructions": (
                "Provide a private local --probe-inputs JSON mapping (outside git) "
                "only after F21 clearance."
            ),
        }
    if err_cls == "auth_forbidden":
        perms = op.required_permissions or "SmartUp External API role + module read permission"
        return {
            "category": "permission_denied_403",
            "bounded_mode": probe.mode if probe else "unknown",
            "required_permissions": perms,
            "operator_instructions": (
                "Request role grant in SmartUp Admin for the designated test org; "
                "do not bypass 403."
            ),
        }
    if err_cls == "auth_unauthenticated" and op_id == "v2_action_export":
        return {
            "category": "project_code_discrepancy_401",
            "bounded_mode": "offset_limit_1",
            "discrepancy": (
                "Path uses /b/anor/api/v2/mcg/action:export (anor) while official doc header "
                "sets project_code='trade'. Probing with 'anor' returned 401."
            ),
            "operator_instructions": (
                "After F21 clearance, execute 1 bounded probe (limit=1, offset=0) "
                "with project_code='trade' first per F19."
            ),
        }
    if err_cls == "org_scope_mismatch":
        return {
            "category": "org_scope_mismatch_suspended",
            "bounded_mode": "cursor_header_limit_1",
            "discrepancy": (
                "Official 21.09.2026 docs confirm v2_order_list streams all company "
                "filials with row-level filial_id."
            ),
            "operator_instructions": (
                "Keep F21 suspension active until admin confirms test-account "
                "isolation and multi-branch feed policy."
            ),
        }
    if err_cls in ("transport_error", "http_server_error"):
        return {
            "category": "server_timeout_or_500_diagnostic",
            "bounded_mode": probe.mode if probe else "modified_1d",
            "diagnostic_procedure": (
                "Review request params (visit:aggregated_export uses DD/MM/YYYY + filial_id; "
                "cashin uses dd.mm.yyyy); use a 1-day range + filial_id manually without retries."
            ),
            "operator_instructions": (
                "Verify server log / gateway timeout budget with SmartUp admin "
                "before manual single-request recheck."
            ),
        }
    return {
        "category": "inconclusive_empty_window",
        "bounded_mode": probe.mode if probe else "modified_1d",
        "required_test_data": (
            f"At least 1 synthetic record for '{op.module}' in the 1-day modified_on window."
        ),
        "operator_instructions": (
            "Seed/identify an authorized synthetic test record in the test org and pass exact "
            "1-day begin/end timestamps; avoid unbounded exports."
        ),
    }


def main() -> int:
    en_doc = json.loads(PORTAL_JSON.read_text(encoding="utf-8"))
    en_by_path = {p["path"]: p for p in en_doc["pages"].values() if p.get("kind") == "endpoint"}

    raw_cat = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    catalog = CatalogDocument.model_validate(raw_cat)

    reconciled_ops: list[OperationSpec] = []
    req_errors_all: list[tuple[str, list[str]]] = []
    resp_errors_all: list[tuple[str, list[str]]] = []

    for op in catalog.operations:
        ep = en_by_path.get(op.path)
        if ep is not None:
            op2 = _reconcile_operation(op, ep)
            # Validate official example against freshly reconciled schemas!
            if op2.synthetic_request_example is not None:
                re_err = validate_request_contract(op2, op2.synthetic_request_example)
                if re_err:
                    req_errors_all.append((op2.id, re_err))
            if op2.synthetic_response_example is not None:
                rp = validate_response_contract(op2, op2.synthetic_response_example)
                if not rp.envelope_valid or rp.field_contract_valid is False:
                    resp_errors_all.append((op2.id, rp.errors))
            reconciled_ops.append(op2)
        else:
            reconciled_ops.append(op.model_copy(update={"enabled": False}))

    if req_errors_all or resp_errors_all:
        print("VALIDATION ERRORS:", req_errors_all[:5], resp_errors_all[:5])
        return 1

    updated_cat = catalog.model_copy(
        update={
            "catalog_version": "0.4.0-alpha",
            "official_docs_release": en_doc.get("release", "21.09.2026"),
            "operations": reconciled_ops,
        }
    )
    CATALOG_PATH.write_text(
        json.dumps(updated_cat.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    # F26 Canonical Evidence Ingestion
    evidence_bundle = ingest_captures_evidence(updated_cat, CAPTURES_DIR)
    ev_json = json.dumps(
        evidence_bundle.model_dump(mode="json", exclude_none=False),
        indent=2,
        ensure_ascii=False,
    )
    EVIDENCE_PATH.write_text(ev_json + "\n", encoding="utf-8")

    ev_by_op = {rec.operation_id: rec for rec in evidence_bundle.records}

    # Section 5 & F29 Complete API Coverage Audit
    old_cov = json.loads(COVERAGE_PATH.read_text(encoding="utf-8"))
    op_audits: list[dict[str, Any]] = []
    for op in reconciled_ops:
        req_count, _ = _count_fields(op.request_schema.fields)
        resp_count, resp_unknown_req = _count_fields(op.response_schema.fields)
        ev = ev_by_op[op.id]
        ambiguities = list(op.request_schema.unknown_semantics_notes or []) + list(
            op.response_schema.unknown_semantics_notes or []
        )
        live_observed = (
            ev.result_classification in ("passed", "inconclusive", "failed")
            and ev.auth_outcome == "authenticated"
        )
        live_sampled = ev.result_classification == "passed"
        has_model = bool(op.request_schema.fields or op.response_schema.fields)
        has_syn = bool(
            op.synthetic_request_example is not None and op.synthetic_response_example is not None
        )
        op_audits.append(
            {
                "operation_id": op.id,
                "path": op.path,
                "risk": op.risk.value,
                "api_version": op.api_version.value,
                "official_origin_badge": op.official_origin_badge or "undocumented",
                "org_scope_model": classify_org_scope_model(op).value,
                "documentation_discovered": True,
                "hierarchical_model_available": has_model,
                "field_level_source_reconciliation_complete": bool(op.official_verified),
                "synthetic_fixture_available": has_syn,
                "synthetic_fixture_validated": bool(op.official_verified),
                "live_response_observed": live_observed,
                "live_row_fields_sampled": live_sampled,
                "full_contract_verified": False,
                "request_field_count": req_count,
                "response_field_count": resp_count,
                "response_unknown_presence_fields": resp_unknown_req,
                "unresolved_ambiguities_count": len(ambiguities),
                "unresolved_ambiguities": ambiguities[:10],
            }
        )

    cov_payload = {
        **old_cov,
        "schema_version": 2,
        "catalog_version": "0.4.0-alpha",
        "audit_summary": {
            "total_operations": len(op_audits),
            "official_source_reconciled": sum(
                1 for a in op_audits if a["field_level_source_reconciliation_complete"]
            ),
            "synthetic_fixtures_validated": sum(
                1 for a in op_audits if a["synthetic_fixture_validated"]
            ),
            "live_responses_observed": sum(1 for a in op_audits if a["live_response_observed"]),
            "live_row_fields_sampled": sum(1 for a in op_audits if a["live_row_fields_sampled"]),
            "full_contract_verified": sum(1 for a in op_audits if a["full_contract_verified"]),
            "total_request_fields": sum(a["request_field_count"] for a in op_audits),
            "total_response_fields": sum(a["response_field_count"] for a in op_audits),
            "total_response_unknown_presence_fields": sum(
                a["response_unknown_presence_fields"] for a in op_audits
            ),
            "operations_with_ambiguities": sum(
                1 for a in op_audits if a["unresolved_ambiguities_count"] > 0
            ),
        },
        "operations": op_audits,
    }
    COVERAGE_PATH.write_text(
        json.dumps(cov_payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    # Section 6 Read Verification Planning on Read Matrix (plans on 46 non-row-verified ops)
    rm = json.loads(READ_MATRIX_PATH.read_text(encoding="utf-8"))
    op_by_id = {op.id: op for op in reconciled_ops}
    for row in rm["operations"]:
        op = op_by_id[row["operation_id"]]
        row["org_scope_model"] = classify_org_scope_model(op).value
        row["safe_test_plan"] = _build_safe_test_plan(
            row["operation_id"], row["status"], row.get("error_classification", "none"), op
        )
    rm["phase"] = "0.2.2"
    rm["live_suspension_active"] = True
    rm["pending_row_verification_count"] = sum(
        1 for row in rm["operations"] if row["status"] != "passed"
    )
    READ_MATRIX_PATH.write_text(
        json.dumps(rm, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    print("Reconciled catalog ops:", len(reconciled_ops))
    print("Evidence summary:", evidence_bundle.summary)
    print("Coverage audit summary:", cov_payload["audit_summary"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
