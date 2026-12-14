"""Offline comparison of synthetic or locally sanitized JSON read captures.

Not a live API client, contract validator, or proof of data parity.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def shape(value: Any) -> Any:
    """Compute an order-independent structural signature for a JSON value."""
    if isinstance(value, dict):
        return ["object", {str(k): shape(v) for k, v in sorted(value.items())}]
    if isinstance(value, list):
        variants = sorted({json.dumps(shape(x), sort_keys=True) for x in value})
        return ["array", [json.loads(x) for x in variants]]
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    raise ValueError("Unsupported JSON type")


def read_shape(payload: Any, key: str) -> tuple[int, Any]:
    """Extract row count and shape while rejecting error and import envelopes."""
    if not isinstance(payload, dict):
        raise ValueError("Expected JSON object")
    if any(k in payload for k in ("error_code", "error", "errors", "successes")):
        raise ValueError("Application error or import envelope; review manually")
    if key not in payload or not isinstance(payload[key], list):
        raise ValueError("Missing or invalid expected read envelope")
    if not all(isinstance(row, dict) for row in payload[key]):
        raise ValueError("Expected object rows")
    return len(payload[key]), shape(payload)


def compare(old: Any, new: Any, key: str) -> dict[str, Any]:
    """Compare row counts and observed JSON shapes between two read captures."""
    n1, s1 = read_shape(old, key)
    n2, s2 = read_shape(new, key)
    return {
        "old_row_count": n1,
        "new_row_count": n2,
        "row_counts_match": n1 == n2,
        "observed_shapes_match": s1 == s2,
        "data_parity_verified": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("--key", required=True, help="Expected envelope key from reviewed contract")
    args = parser.parse_args()
    try:
        old_obj = json.loads(args.old.read_text(encoding="utf-8"))
        new_obj = json.loads(args.new.read_text(encoding="utf-8"))
        result = compare(old_obj, new_obj, args.key)
    except (OSError, ValueError, RecursionError):
        print("Comparison blocked: unreadable or unexpected capture; review locally.")
        return 2
    print(json.dumps(result, indent=2))
    return 0 if result["row_counts_match"] and result["observed_shapes_match"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
