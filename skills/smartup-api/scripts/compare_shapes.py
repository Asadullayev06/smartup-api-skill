"""Offline structural and semantic comparison of sanitized JSON read captures (F10).

Works standalone with Python 3.12+ stdlib. Never certifies full production parity.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

KEY_CANDIDATES = (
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
    "cashin_id",
    "operation_id",
    "logistics_id",
    "robot_id",
    "room_id",
    "warehouse_id",
)
DATE_PATTERNS = (
    (re.compile(r"^\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}:\d{2}\.\d+$"), "%d.%m.%Y %H:%M:%S.%f"),
    (re.compile(r"^\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}:\d{2}$"), "%d.%m.%Y %H:%M:%S"),
    (re.compile(r"^\d{2}\.\d{2}\.\d{4}$"), "%d.%m.%Y"),
    (re.compile(r"^\d{2}/\d{2}/\d{4}$"), "%d/%m/%Y"),
    (re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$"), "%Y-%m-%dT%H:%M:%S"),
    (re.compile(r"^\d{4}-\d{2}-\d{2}$"), "%Y-%m-%d"),
)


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


def _try_decimal(val: Any) -> Decimal | None:
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return Decimal(str(val))
    if isinstance(val, str) and val.strip():
        s = val.strip()
        if s.count(".") > 1 or (s.startswith("0") and len(s) > 1 and s[1].isdigit()):
            return None
        try:
            return Decimal(s)
        except InvalidOperation:
            return None
    return None


def _try_dt(val: Any) -> datetime | None:
    if not isinstance(val, str):
        return None
    for pat, fmt in DATE_PATTERNS:
        if pat.fullmatch(val.strip()):
            try:
                return datetime.strptime(val.strip(), fmt)
            except ValueError:
                return None
    return None


def _diff_semantic(
    old_v: Any,
    new_v: Any,
    path: str,
    mismatched: set[str],
    drifts: set[str],
) -> None:
    if type(old_v) is type(new_v) and old_v == new_v:
        return
    if isinstance(old_v, dict) and isinstance(new_v, dict):
        for k in sorted(set(old_v) | set(new_v)):
            if k not in old_v or k not in new_v:
                mismatched.add(f"{path}.{k}")
            else:
                _diff_semantic(old_v[k], new_v[k], f"{path}.{k}", mismatched, drifts)
        return
    if isinstance(old_v, list) and isinstance(new_v, list):
        if len(old_v) != len(new_v):
            mismatched.add(path)
            return
        for idx, (a, b) in enumerate(zip(old_v, new_v, strict=True)):
            _diff_semantic(a, b, f"{path}[{idx}]", mismatched, drifts)
        return
    d1, d2 = _try_decimal(old_v), _try_decimal(new_v)
    if d1 is not None and d2 is not None:
        (drifts if d1 == d2 else mismatched).add(path)
        return
    t1, t2 = _try_dt(old_v), _try_dt(new_v)
    if t1 is not None and t2 is not None:
        (drifts if t1 == t2 else mismatched).add(path)
        return
    mismatched.add(path)


def compare(old: Any, new: Any, key: str) -> dict[str, Any]:
    """Compare row counts, observed JSON shapes, and semantic equivalence."""
    n1, s1 = read_shape(old, key)
    n2, s2 = read_shape(new, key)
    old_rows = old[key]
    new_rows = new[key]
    mismatched: set[str] = set()
    drifts: set[str] = set()
    align_key: str | None = None
    for cand in KEY_CANDIDATES:
        ov = [r.get(cand) for r in old_rows if r.get(cand) is not None]
        nv = [r.get(cand) for r in new_rows if r.get(cand) is not None]
        if (
            old_rows
            and new_rows
            and len(ov) == len(old_rows)
            and len(nv) == len(new_rows)
            and len({str(x) for x in ov}) == len(old_rows)
            and len({str(x) for x in nv}) == len(new_rows)
        ):
            align_key = cand
            break
    if align_key:
        om = {str(r[align_key]): r for r in old_rows}
        nm = {str(r[align_key]): r for r in new_rows}
        if set(om) != set(nm):
            mismatched.add(f"{key}.{align_key}")
        for k in sorted(set(om) & set(nm)):
            _diff_semantic(om[k], nm[k], key, mismatched, drifts)
    else:
        for r1, r2 in zip(old_rows, new_rows, strict=False):
            _diff_semantic(r1, r2, key, mismatched, drifts)

    return {
        "old_row_count": n1,
        "new_row_count": n2,
        "row_counts_match": n1 == n2,
        "observed_shapes_match": s1 == s2,
        "alignment_key": align_key,
        "semantic_values_match": n1 == n2 and not mismatched,
        "mismatched_field_paths": sorted(mismatched),
        "representation_drift_paths": sorted(drifts),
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
    ok = (
        result["row_counts_match"]
        and result["observed_shapes_match"]
        and result["semantic_values_match"]
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
