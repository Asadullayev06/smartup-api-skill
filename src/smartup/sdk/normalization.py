"""Reusable wire normalization helpers preserving exact Decimal amounts and IDs."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from smartup.contracts import normalize_decimal_value
from smartup.models import FieldSummary, OperationSpec

_DATE_PARSERS: tuple[tuple[re.Pattern[str], str, bool], ...] = (
    (
        re.compile(r"^\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}:\d{2}\.\d+$"),
        "%d.%m.%Y %H:%M:%S.%f",
        True,
    ),
    (re.compile(r"^\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}:\d{2}$"), "%d.%m.%Y %H:%M:%S", True),
    (re.compile(r"^\d{2}\.\d{2}\.\d{4}$"), "%d.%m.%Y", False),
    (re.compile(r"^\d{2}/\d{2}/\d{4}$"), "%d/%m/%Y", False),
    (
        re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+$"),
        "%Y-%m-%dT%H:%M:%S.%f",
        True,
    ),
    (re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$"), "%Y-%m-%dT%H:%M:%S", True),
    (re.compile(r"^\d{4}-\d{2}-\d{2}$"), "%Y-%m-%d", False),
)



@dataclass(frozen=True)
class NormalizedFieldValue:
    """Pairs exact raw wire value with normalized business representation."""

    wire_value: Any
    normalized_value: Any
    normalized_type: str
    was_empty_string: bool = False


def normalize_decimal(
    value: Any,
    *,
    field_name: str = "value",
    allow_null: bool = True,
    allow_empty: bool = True,
) -> Decimal | None:
    """Normalize numeric or numeric-string values into finite Decimal without float loss."""
    if value is None:
        if not allow_null:
            raise ValueError(f"{field_name}: null value not allowed for Decimal field")
        return None
    if value == "":
        if not allow_empty:
            raise ValueError(f"{field_name}: empty string not allowed for Decimal field")
        return None
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{field_name}: non-finite float not allowed")
    return normalize_decimal_value(value, field_name=field_name)


def normalize_quantity(
    value: Any,
    *,
    field_name: str = "quantity",
    allow_null: bool = True,
    allow_empty: bool = True,
) -> Decimal | None:
    """Normalize SmartUp quantity values as finite Decimal."""
    return normalize_decimal(
        value,
        field_name=field_name,
        allow_null=allow_null,
        allow_empty=allow_empty,
    )


def normalize_identifier(value: Any) -> str | None:
    """Preserve identifiers and codes as strings without stripping leading zeros."""
    if value is None or isinstance(value, bool):
        return None
    text = str(value)
    return None if text == "" else text


def normalize_currency_code(value: Any) -> str | None:
    """Normalize explicit currency code without silently defaulting to any currency."""
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    return text or None


def normalize_boolean_flag(value: Any) -> bool | None:
    """Normalize vendor boolean flags ('Y'/'N', '1'/'0', bool) without guessing unknowns."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        norm = value.strip().upper()
        if norm in ("Y", "YES", "TRUE", "1"):
            return True
        if norm in ("N", "NO", "FALSE", "0"):
            return False
    return None


def normalize_status_code(value: Any) -> str | None:
    """Preserve exact vendor status or document-type codes."""
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    return text or None


def normalize_temporal(
    value: Any,
    *,
    timezone_name: str = "Asia/Tashkent",
    field_name: str = "date",
) -> date | datetime | None:
    """Parse documented SmartUp date/datetime formats, attaching tzinfo to datetimes."""
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field_name}: expected temporal string, got {type(value).__name__}")
    text = value.strip()
    if not text:
        return None
    tz = ZoneInfo(timezone_name)
    for pattern, fmt, has_time in _DATE_PARSERS:
        if pattern.fullmatch(text):
            parsed = datetime.strptime(text, fmt)
            if has_time:
                return parsed.replace(tzinfo=tz).astimezone(UTC)
            return parsed.date()
    raise ValueError(f"{field_name}: unrecognized SmartUp temporal format")


def _field_lookup(fields: list[FieldSummary]) -> dict[str, FieldSummary]:
    return {f.name: f for f in fields}


_BOOL_FLAG_EXACT = frozenset({"on_balance", "with_card", "has_limit", "active", "state"})
_AMOUNT_TOKENS = frozenset({"amount", "price", "sum", "total", "cost", "balance", "margin"})
_QTY_TOKENS = frozenset({"quant", "quantity", "qty", "count", "weight", "volume"})
_NON_NUMERIC_SUFFIXES = (
    "_name",
    "_note",
    "_label",
    "_desc",
    "_description",
    "_type",
    "_mode",
    "_number",
    "_num",
    "_no",
    "_status",
    "_date",
    "_time",
    "_at",
    "_tin",
    "_phone",
)


def _normalize_scalar(
    key: str,
    raw_val: Any,
    spec: FieldSummary | None,
    *,
    timezone_name: str,
) -> Any:
    key_l = key.lower()
    if raw_val is None or raw_val == "":
        return None
    if key_l in ("currency_code", "currency"):
        return normalize_currency_code(raw_val)
    if key_l == "status" or key_l.endswith("_kind") or key_l == "doc_type":
        return normalize_status_code(raw_val)
    if key_l == "id" or key_l.endswith("_id") or key_l.endswith("_code") or key_l == "code":
        return normalize_identifier(raw_val)
    if spec is not None and (spec.type.startswith("date") or spec.type == "datetime"):
        return normalize_temporal(raw_val, timezone_name=timezone_name, field_name=key)
    if spec is not None and spec.type in ("decimal", "number"):
        return normalize_decimal(raw_val, field_name=key)
    if (
        (spec is not None and spec.type == "boolean")
        or key_l in _BOOL_FLAG_EXACT
        or any(key_l.startswith(h) for h in ("is_", "has_", "with_", "on_", "affects_"))
        or key_l.endswith("_flag")
    ):
        bool_val = normalize_boolean_flag(raw_val)
        return bool_val if bool_val is not None else raw_val

    tokens = set(key_l.split("_"))
    if not key_l.endswith(_NON_NUMERIC_SUFFIXES) and not (
        isinstance(raw_val, str) and raw_val.strip().upper() in ("Y", "N")
    ):
        if tokens & _AMOUNT_TOKENS:
            return normalize_decimal(raw_val, field_name=key)
        if tokens & _QTY_TOKENS:
            return normalize_quantity(raw_val, field_name=key)
    return raw_val


def normalize_row(
    operation: OperationSpec,
    row: Mapping[str, Any],
    *,
    timezone_name: str = "Asia/Tashkent",
) -> dict[str, Any]:
    """Normalize known response row fields into clean Python types while keeping IDs verbatim."""
    pk = operation.response_schema.primary_collection_key
    row_specs: list[FieldSummary] = []
    if pk:
        for f in operation.response_schema.fields:
            if f.name == pk:
                row_specs = f.children or (f.items.children if f.items and f.items.children else [])
                break
    else:
        row_specs = operation.response_schema.fields

    spec_map = _field_lookup(row_specs)
    normalized: dict[str, Any] = {}
    for key, raw_val in row.items():
        spec = spec_map.get(key)
        if raw_val is None or raw_val == "":
            normalized[key] = None
        elif isinstance(raw_val, dict):
            normalized[key] = _normalize_nested_dict(
                raw_val,
                spec.children if spec and spec.children else [],
                timezone_name=timezone_name,
            )
        elif isinstance(raw_val, list):
            child_specs = (
                spec.children
                if spec is not None and spec.children
                else (spec.items.children if spec and spec.items and spec.items.children else [])
            )
            normalized[key] = [
                _normalize_nested_dict(item, child_specs, timezone_name=timezone_name)
                if isinstance(item, dict)
                else item
                for item in raw_val
            ]
        else:
            normalized[key] = _normalize_scalar(
                key, raw_val, spec, timezone_name=timezone_name
            )
    return normalized


def _normalize_nested_dict(
    data: Mapping[str, Any],
    fields: list[FieldSummary],
    *,
    timezone_name: str,
) -> dict[str, Any]:
    spec_map = _field_lookup(fields)
    out: dict[str, Any] = {}
    for k, val in data.items():
        spec = spec_map.get(k)
        if val is None or val == "":
            out[k] = None
        elif isinstance(val, dict):
            out[k] = _normalize_nested_dict(
                val,
                spec.children if spec and spec.children else [],
                timezone_name=timezone_name,
            )
        elif isinstance(val, list):
            child_specs = (
                spec.children
                if spec is not None and spec.children
                else (spec.items.children if spec and spec.items and spec.items.children else [])
            )
            out[k] = [
                _normalize_nested_dict(item, child_specs, timezone_name=timezone_name)
                if isinstance(item, dict)
                else item
                for item in val
            ]
        else:
            out[k] = _normalize_scalar(k, val, spec, timezone_name=timezone_name)
    return out
