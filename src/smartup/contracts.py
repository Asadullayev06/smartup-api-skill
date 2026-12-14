"""Hierarchical field-level contract validation for requests, responses, and fixtures (F07/F08/F13).

All validation error messages report field paths and structural/type expectations only;
raw field values, business records, and identifiers are never included (F17).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from smartup.models import FieldSummary, OperationSpec

_DATE_PATTERNS: dict[str, re.Pattern[str]] = {
    "date(dd.mm.yyyy)": re.compile(r"^\d{2}\.\d{2}\.\d{4}$"),
    "date(dd.mm.yyyy hh24:mi:ss)": re.compile(r"^\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}:\d{2}$"),
    "date(dd.mm.yyyy hh24:mi:ss.ff)": re.compile(
        r"^\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}:\d{2}(?:\.\d+)?$"
    ),
    "date(dd/mm/yyyy)": re.compile(r"^\d{2}/\d{2}/\d{4}$"),
    "date(yyyy-mm-ddThh24:mi:ss)": re.compile(
        r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?$"
    ),
}
_GENERIC_DATE_RE = re.compile(
    r"^(?:\d{2}[./]\d{2}[./]\d{4}(?: \d{2}:\d{2}:\d{2}(?:\.\d+)?)?"
    r"|\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?)?)$"
)
_STRING_LEN_RE = re.compile(r"^string\((\d+)\)$")
_NUMERIC_STR_RE = re.compile(r"^-?\d+(?:\.\d+)?$")


@dataclass(frozen=True)
class ContractValidationReport:
    """Sanitized result of validating a response or request against hierarchical contracts."""

    envelope_valid: bool
    field_contract_available: bool
    field_contract_valid: bool | None
    errors: list[str]


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_integer(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def normalize_decimal_value(value: Any, *, field_name: str = "value") -> Decimal:
    """Parse numeric or numeric-string values as exact finite Decimal without float loss (F24)."""
    if isinstance(value, bool):
        raise ValueError(f"{field_name}: boolean cannot be normalized to Decimal")
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, int):
        dec = Decimal(value)
    elif isinstance(value, float):
        dec = Decimal(str(value))
    elif isinstance(value, str):
        stripped = value.strip()
        if not stripped or not _NUMERIC_STR_RE.fullmatch(stripped):
            raise ValueError(f"{field_name}: invalid numeric string for Decimal normalization")
        try:
            dec = Decimal(stripped)
        except InvalidOperation as exc:
            raise ValueError(f"{field_name}: invalid Decimal literal") from exc
    else:
        raise ValueError(f"{field_name}: expected numeric or numeric_string for Decimal")
    if not dec.is_finite():
        raise ValueError(f"{field_name}: non-finite Decimal not allowed")
    return dec


def _matches_wire_variant(value: Any, variant: str) -> bool:
    if variant == "empty_string":
        return bool(value == "")
    if variant == "numeric_string":
        return isinstance(value, str) and bool(_NUMERIC_STR_RE.fullmatch(value.strip()))
    if variant == "string":
        return isinstance(value, str)
    if variant in ("number", "decimal"):
        return _is_number(value)
    if variant == "integer":
        return _is_integer(value)
    if variant == "boolean":
        return isinstance(value, bool)
    return False


def _validate_scalar_or_container(
    value: Any,
    spec: FieldSummary,
    path: str,
    errors: list[str],
    *,
    strict_string_lengths: bool = False,
    strict_nullability: bool = False,
) -> None:
    if value is None:
        if spec.nullable is False:
            errors.append(f"{path}: null value not allowed for '{spec.type}'")
        elif spec.nullable is None and (strict_nullability or spec.required == "required"):
            errors.append(f"{path}: null value disallowed when nullability is unknown/required")
        return

    if value == "":
        if spec.empty_string_accepted is False:
            errors.append(f"{path}: empty string not accepted")
            return
        if spec.empty_string_accepted is True or (
            spec.wire_spec is not None and "empty_string" in spec.wire_spec.supported_wire_variants
        ):
            return

    ftype = spec.type.strip()
    len_match = _STRING_LEN_RE.fullmatch(ftype)
    wire_variants = spec.wire_spec.supported_wire_variants if spec.wire_spec else []

    if (
        wire_variants
        and ftype not in ("object", "array")
        and not ftype.startswith("date")
        and ftype != "datetime"
    ):
        if any(_matches_wire_variant(value, v) for v in wire_variants):
            if isinstance(value, str) and strict_string_lengths and len_match is not None:
                max_len = int(len_match.group(1))
                if len(value) > max_len:
                    errors.append(f"{path}: string length exceeds max {max_len}")
            if spec.enum is not None and str(value) not in spec.enum:
                errors.append(f"{path}: value not in allowed enum")
            return
        errors.append(
            f"{path}: expected one of wire variants {wire_variants}, got {type(value).__name__}"
        )
        return

    if ftype == "string" or len_match is not None:
        if not isinstance(value, str):
            errors.append(f"{path}: expected {ftype}, got {type(value).__name__}")
            return
        if strict_string_lengths and len_match is not None:
            max_len = int(len_match.group(1))
            if len(value) > max_len:
                errors.append(f"{path}: string length exceeds max {max_len}")
    elif ftype == "numeric_string":
        if not isinstance(value, str):
            errors.append(f"{path}: expected numeric_string, got {type(value).__name__}")
            return
        if value == "" and spec.nullable is True:
            return
        if not _NUMERIC_STR_RE.fullmatch(value.strip()):
            errors.append(f"{path}: expected numeric_string, got {type(value).__name__}")
            return
    elif ftype in ("number", "decimal"):
        if not _is_number(value):
            errors.append(f"{path}: expected {ftype}, got {type(value).__name__}")
            return
    elif ftype == "integer":
        if not _is_integer(value):
            errors.append(f"{path}: expected integer, got {type(value).__name__}")
            return
    elif ftype == "boolean":
        if not isinstance(value, bool):
            errors.append(f"{path}: expected boolean, got {type(value).__name__}")
            return
    elif ftype in ("array of numbers", "number array"):
        if not isinstance(value, list) or not all(_is_number(x) for x in value):
            errors.append(f"{path}: expected {ftype}")
            return
    elif ftype in ("array of string", "string array"):
        if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
            errors.append(f"{path}: expected {ftype}")
            return
    elif ftype in _DATE_PATTERNS:
        if not isinstance(value, str) or not _DATE_PATTERNS[ftype].fullmatch(value):
            errors.append(f"{path}: expected {ftype} string")
            return
    elif ftype in ("date", "datetime"):
        if not isinstance(value, str) or not _GENERIC_DATE_RE.fullmatch(value):
            errors.append(f"{path}: expected {ftype} string")
            return
    elif ftype == "object":
        if not isinstance(value, dict):
            errors.append(f"{path}: expected object, got {type(value).__name__}")
            return
        if spec.children:
            _validate_object_fields(
                value,
                spec.children,
                path,
                errors,
                strict_string_lengths=strict_string_lengths,
                strict_nullability=strict_nullability,
            )
    elif ftype == "array":
        if not isinstance(value, list):
            errors.append(f"{path}: expected array, got {type(value).__name__}")
            return
        for idx, elem in enumerate(value):
            elem_path = f"{path}[{idx}]"
            if spec.children is not None:
                if not isinstance(elem, dict):
                    errors.append(
                        f"{elem_path}: expected object element, got {type(elem).__name__}"
                    )
                    continue
                _validate_object_fields(
                    elem,
                    spec.children,
                    elem_path,
                    errors,
                    strict_string_lengths=strict_string_lengths,
                    strict_nullability=strict_nullability,
                )
            elif spec.items is not None:
                _validate_scalar_or_container(
                    elem,
                    spec.items,
                    elem_path,
                    errors,
                    strict_string_lengths=strict_string_lengths,
                    strict_nullability=strict_nullability,
                )
    else:
        errors.append(f"{path}: unsupported contract field type '{ftype}'")
        return

    if spec.enum is not None and str(value) not in spec.enum:
        errors.append(f"{path}: value not in allowed enum")


def _validate_object_fields(
    obj: dict[str, Any],
    fields: list[FieldSummary],
    prefix: str,
    errors: list[str],
    *,
    strict_string_lengths: bool = False,
    strict_nullability: bool = False,
) -> None:
    for spec in fields:
        field_path = f"{prefix}.{spec.name}" if prefix else spec.name
        if spec.name not in obj:
            if spec.required == "required":
                errors.append(f"{field_path}: missing required field")
            continue
        _validate_scalar_or_container(
            obj[spec.name],
            spec,
            field_path,
            errors,
            strict_string_lengths=strict_string_lengths,
            strict_nullability=strict_nullability,
        )


def _find_collection_row_fields(operation: OperationSpec) -> list[FieldSummary] | None:
    pk = operation.response_schema.primary_collection_key
    if not pk:
        return None
    for f in operation.response_schema.fields:
        if f.name == pk:
            if f.children:
                return f.children
            if f.items and f.items.children:
                return f.items.children
    return None


def validate_response_contract(
    operation: OperationSpec,
    payload: Any,
    *,
    strict_string_lengths: bool = False,
    strict_nullability: bool = False,
) -> ContractValidationReport:
    """Validate response envelope and hierarchical row fields against operation contract."""
    if not isinstance(payload, dict):
        return ContractValidationReport(
            envelope_valid=False,
            field_contract_available=False,
            field_contract_valid=False,
            errors=[f"<root>: expected object, got {type(payload).__name__}"],
        )

    errors: list[str] = []
    pk = operation.response_schema.primary_collection_key
    if pk is None:
        if not operation.response_schema.fields:
            return ContractValidationReport(
                envelope_valid=False,
                field_contract_available=False,
                field_contract_valid=None,
                errors=["catalog lacks primary_collection_key and response fields"],
            )
        _validate_object_fields(
            payload,
            operation.response_schema.fields,
            "",
            errors,
            strict_string_lengths=strict_string_lengths,
            strict_nullability=strict_nullability,
        )
        ok = len(errors) == 0
        return ContractValidationReport(
            envelope_valid=ok,
            field_contract_available=True,
            field_contract_valid=ok,
            errors=errors,
        )

    if pk not in payload:
        return ContractValidationReport(
            envelope_valid=False,
            field_contract_available=False,
            field_contract_valid=False,
            errors=[f"{pk}: missing primary collection key"],
        )

    collection = payload[pk]
    if not isinstance(collection, list):
        return ContractValidationReport(
            envelope_valid=False,
            field_contract_available=False,
            field_contract_valid=False,
            errors=[f"{pk}: expected array, got {type(collection).__name__}"],
        )

    # Validate top-level envelope structure (only hierarchical envelope fields, not flat list)
    envelope_fields = [
        f
        for f in operation.response_schema.fields
        if f.name in operation.response_schema.envelope_keys or f.name == pk
    ]
    row_fields = _find_collection_row_fields(operation)
    field_contract_available = row_fields is not None and len(row_fields) > 0

    for spec in envelope_fields:
        if spec.name not in payload:
            if spec.required == "required":
                errors.append(f"{spec.name}: missing required envelope field")
            continue
        if spec.name == pk:
            continue
        _validate_scalar_or_container(
            payload[spec.name],
            spec,
            spec.name,
            errors,
            strict_string_lengths=strict_string_lengths,
            strict_nullability=strict_nullability,
        )

    if operation.response_schema.has_limits_object is True:
        if "limits" not in payload:
            msg = "limits: missing required limits object"
            if not any(e.startswith("limits:") for e in errors):
                errors.append(msg)
        else:
            limits = payload["limits"]
            if not isinstance(limits, dict):
                errors.append(f"limits: expected object, got {type(limits).__name__}")

    envelope_valid = len(errors) == 0

    if not collection:
        return ContractValidationReport(
            envelope_valid=envelope_valid,
            field_contract_available=field_contract_available,
            field_contract_valid=None,
            errors=errors,
        )

    row_errors: list[str] = []
    for idx, row in enumerate(collection):
        if not isinstance(row, dict):
            row_errors.append(f"{pk}[{idx}]: expected object row, got {type(row).__name__}")
            continue
        if row_fields:
            _validate_object_fields(
                row,
                row_fields,
                f"{pk}[{idx}]",
                row_errors,
                strict_string_lengths=strict_string_lengths,
                strict_nullability=strict_nullability,
            )

    all_errors = errors + row_errors
    if not field_contract_available and not row_errors:
        return ContractValidationReport(
            envelope_valid=envelope_valid and len(row_errors) == 0,
            field_contract_available=False,
            field_contract_valid=None,
            errors=all_errors,
        )

    return ContractValidationReport(
        envelope_valid=envelope_valid,
        field_contract_available=field_contract_available,
        field_contract_valid=(len(row_errors) == 0),
        errors=all_errors,
    )


def validate_request_contract(
    operation: OperationSpec,
    payload: Any,
    *,
    strict_string_lengths: bool = False,
    strict_nullability: bool = False,
) -> list[str]:
    """Validate a request payload against the operation's hierarchical request_schema."""
    root_array_specs = [
        f for f in operation.request_schema.fields if f.name == "(root)" and f.type == "array"
    ]
    if root_array_specs:
        errors: list[str] = []
        _validate_scalar_or_container(
            payload,
            root_array_specs[0],
            "(root)",
            errors,
            strict_string_lengths=strict_string_lengths,
            strict_nullability=strict_nullability,
        )
        return errors

    if not isinstance(payload, dict):
        return [f"<root>: expected object, got {type(payload).__name__}"]
    errors = []
    allowed_roots = set(operation.request_schema.root_keys)
    if allowed_roots:
        for k in payload:
            if k not in allowed_roots:
                errors.append(f"{k}: undocumented root key")
    root_fields = [
        f
        for f in operation.request_schema.fields
        if not allowed_roots or f.name in allowed_roots
    ]
    _validate_object_fields(
        payload,
        root_fields,
        "",
        errors,
        strict_string_lengths=strict_string_lengths,
        strict_nullability=strict_nullability,
    )
    return errors
