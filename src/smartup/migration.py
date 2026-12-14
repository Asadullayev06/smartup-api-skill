"""Offline migration capture comparison and response envelope diagnostics.

Compares synthetic or locally sanitized JSON captures only; never certifies data parity.
"""

from __future__ import annotations

import json
from typing import Any

from smartup.security import sanitize_error_message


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
