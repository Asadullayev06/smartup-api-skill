"""Offline migration capture comparison and semantic parity diagnostics (F10).

Compares synthetic or locally sanitized JSON captures only; never certifies full
production data parity from bounded captures.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from smartup.security import sanitize_error_message

DEFAULT_BUSINESS_KEY_CANDIDATES: tuple[str, ...] = (
    "external_id",
    "deal_id",
    "code",
    "id",
    "visit_id",
    "movement_id",
    "stocktaking_id",
    "writeoff_id",
    "return_id",
    "input_id",
    "purchase_id",
    "extra_cost_id",
    "cashin_id",
    "operation_id",
    "logistics_id",
    "robot_id",
    "room_id",
    "warehouse_id",
    "product_code",
    "person_code",
)

_DATE_FORMAT_CANDIDATES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}:\d{2}\.\d+$"), "%d.%m.%Y %H:%M:%S.%f"),
    (re.compile(r"^\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}:\d{2}$"), "%d.%m.%Y %H:%M:%S"),
    (re.compile(r"^\d{2}\.\d{2}\.\d{4}$"), "%d.%m.%Y"),
    (re.compile(r"^\d{2}/\d{2}/\d{4}$"), "%d/%m/%Y"),
    (re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+$"), "%Y-%m-%dT%H:%M:%S.%f"),
    (re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$"), "%Y-%m-%dT%H:%M:%S"),
    (re.compile(r"^\d{4}-\d{2}-\d{2}$"), "%Y-%m-%d"),
)


def json_shape(value: Any) -> Any:
    """Compute a structural type signature independent of array row ordering."""
    if isinstance(value, dict):
        return ["object", {str(k): json_shape(v) for k, v in sorted(value.items())}]
    if isinstance(value, list):
        variants = sorted({json.dumps(json_shape(item), sort_keys=True) for item in value})
        return ["array", [json.loads(variant) for variant in variants]]
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    raise ValueError(f"Unsupported JSON value type: {type(value).__name__}")


def inspect_response_envelope(payload: Any, *, expected_key: str) -> dict[str, Any]:
    """Classify a SmartUp response envelope, detecting HTTP-200 application errors and limits."""
    if not isinstance(payload, dict):
        raise ValueError("Expected JSON object response payload")

    if "error_code" in payload or "error" in payload:
        msg = sanitize_error_message(str(payload.get("message") or payload.get("error") or ""))
        raise ValueError(f"Application error envelope detected: {msg}")

    if "errors" in payload or "successes" in payload:
        raise ValueError("Import/action result envelope (successes/errors); review manually")

    rows = payload.get(expected_key)
    if not isinstance(rows, list):
        raise ValueError(f"Missing or non-list expected envelope key '{expected_key}'")
    if not all(isinstance(row, dict) for row in rows):
        raise ValueError(f"Expected object rows under '{expected_key}'")

    limits = payload.get("limits")
    has_limits = isinstance(limits, dict)
    meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else payload.get("metadata")

    return {
        "row_count": len(rows),
        "shape": json_shape(payload),
        "has_limits": has_limits,
        "meta": meta if isinstance(meta, dict) else None,
    }


def compare_captures(
    old_payload: Any,
    new_payload: Any,
    *,
    expected_key: str,
) -> dict[str, Any]:
    """Compare two sanitized JSON read captures by row count and observed structural shape."""
    old_info = inspect_response_envelope(old_payload, expected_key=expected_key)
    new_info = inspect_response_envelope(new_payload, expected_key=expected_key)
    return {
        "expected_key": expected_key,
        "old_row_count": old_info["row_count"],
        "new_row_count": new_info["row_count"],
        "row_counts_match": old_info["row_count"] == new_info["row_count"],
        "observed_shapes_match": old_info["shape"] == new_info["shape"],
        "old_has_limits": old_info["has_limits"],
        "new_has_limits": new_info["has_limits"],
        "data_parity_verified": False,
    }


def _try_decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    if isinstance(value, str) and value.strip():
        stripped = value.strip()
        # Avoid treating dates like "15.01.2026" or codes with leading zeros as numbers
        has_leading_zero = (
            stripped.startswith("0") and len(stripped) > 1 and stripped[1].isdigit()
        )
        if stripped.count(".") > 1 or has_leading_zero:
            return None
        try:
            return Decimal(stripped)
        except InvalidOperation:
            return None
    return None


def _try_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    for pat, fmt in _DATE_FORMAT_CANDIDATES:
        if pat.fullmatch(text):
            try:
                return datetime.strptime(text, fmt)
            except ValueError:
                return None
    return None


def _diff_values_semantic(
    old_val: Any,
    new_val: Any,
    path: str,
    *,
    mismatched_fields: set[str],
    representation_drifts: set[str],
    missing_fields: set[str],
    extra_fields: set[str],
) -> None:
    if type(old_val) is type(new_val) and old_val == new_val:
        return

    if isinstance(old_val, dict) and isinstance(new_val, dict):
        all_keys = sorted(set(old_val) | set(new_val))
        for k in all_keys:
            child_path = f"{path}.{k}"
            if k not in old_val:
                extra_fields.add(child_path)
            elif k not in new_val:
                missing_fields.add(child_path)
            else:
                _diff_values_semantic(
                    old_val[k],
                    new_val[k],
                    child_path,
                    mismatched_fields=mismatched_fields,
                    representation_drifts=representation_drifts,
                    missing_fields=missing_fields,
                    extra_fields=extra_fields,
                )
        return

    if isinstance(old_val, list) and isinstance(new_val, list):
        if len(old_val) != len(new_val):
            mismatched_fields.add(path)
            return
        for idx, (a, b) in enumerate(zip(old_val, new_val, strict=True)):
            _diff_values_semantic(
                a,
                b,
                f"{path}[{idx}]",
                mismatched_fields=mismatched_fields,
                representation_drifts=representation_drifts,
                missing_fields=missing_fields,
                extra_fields=extra_fields,
            )
        return

    d_old = _try_decimal(old_val)
    d_new = _try_decimal(new_val)
    if d_old is not None and d_new is not None:
        if d_old == d_new:
            representation_drifts.add(path)
            return
        mismatched_fields.add(path)
        return

    dt_old = _try_datetime(old_val)
    dt_new = _try_datetime(new_val)
    if dt_old is not None and dt_new is not None:
        if dt_old == dt_new:
            representation_drifts.add(path)
            return
        mismatched_fields.add(path)
        return

    mismatched_fields.add(path)


def _select_business_key(
    old_rows: list[dict[str, Any]],
    new_rows: list[dict[str, Any]],
    key_fields: Sequence[str],
) -> str | None:
    if not old_rows or not new_rows:
        return None
    for candidate in key_fields:
        old_vals = [r.get(candidate) for r in old_rows if r.get(candidate) is not None]
        new_vals = [r.get(candidate) for r in new_rows if r.get(candidate) is not None]
        if (
            len(old_vals) == len(old_rows)
            and len(new_vals) == len(new_rows)
            and len({str(v) for v in old_vals}) == len(old_rows)
            and len({str(v) for v in new_vals}) == len(new_rows)
        ):
            return candidate
    return None


def compare_captures_semantic(
    old_payload: Any,
    new_payload: Any,
    *,
    expected_key: str,
    key_fields: Sequence[str] = DEFAULT_BUSINESS_KEY_CANDIDATES,
) -> dict[str, Any]:
    """Perform semantic field- and record-level migration comparison (F10).

    Aligns rows by unique business key when available, checks semantic numeric (Decimal)
    and date equivalence separately from representation drift, and reports sanitized
    field paths and counts only (never raw tenant values or IDs).
    """
    base = compare_captures(old_payload, new_payload, expected_key=expected_key)
    old_rows: list[dict[str, Any]] = old_payload[expected_key]
    new_rows: list[dict[str, Any]] = new_payload[expected_key]

    matched_key = _select_business_key(old_rows, new_rows, key_fields)
    mismatched_fields: set[str] = set()
    representation_drifts: set[str] = set()
    missing_fields: set[str] = set()
    extra_fields: set[str] = set()

    if matched_key is not None:
        old_by_key = {str(r[matched_key]): r for r in old_rows}
        new_by_key = {str(r[matched_key]): r for r in new_rows}
        missing_record_count = len(set(old_by_key) - set(new_by_key))
        extra_record_count = len(set(new_by_key) - set(old_by_key))
        common_keys = sorted(set(old_by_key) & set(new_by_key))
        compared_rows = len(common_keys)
        for k in common_keys:
            _diff_values_semantic(
                old_by_key[k],
                new_by_key[k],
                expected_key,
                mismatched_fields=mismatched_fields,
                representation_drifts=representation_drifts,
                missing_fields=missing_fields,
                extra_fields=extra_fields,
            )
    else:
        missing_record_count = max(0, len(old_rows) - len(new_rows))
        extra_record_count = max(0, len(new_rows) - len(old_rows))
        compared_rows = min(len(old_rows), len(new_rows))
        for old_row, new_row in zip(
            old_rows[:compared_rows], new_rows[:compared_rows], strict=True
        ):
            _diff_values_semantic(
                old_row,
                new_row,
                expected_key,
                mismatched_fields=mismatched_fields,
                representation_drifts=representation_drifts,
                missing_fields=missing_fields,
                extra_fields=extra_fields,
            )

    semantic_match = (
        base["row_counts_match"]
        and missing_record_count == 0
        and extra_record_count == 0
        and not mismatched_fields
        and not missing_fields
        and not extra_fields
    )

    return {
        **base,
        "alignment_key": matched_key,
        "compared_record_count": compared_rows,
        "missing_record_count": missing_record_count,
        "extra_record_count": extra_record_count,
        "mismatched_field_paths": sorted(mismatched_fields),
        "representation_drift_paths": sorted(representation_drifts),
        "missing_field_paths": sorted(missing_fields),
        "extra_field_paths": sorted(extra_fields),
        "semantic_values_match": semantic_match,
        # Bounded/synthetic captures alone never certify full-dataset production parity.
        "data_parity_verified": False,
    }
