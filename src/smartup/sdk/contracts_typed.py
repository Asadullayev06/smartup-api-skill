"""Typed hierarchical contract models with permissive observation vs strict verified modes."""

from __future__ import annotations

import keyword
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from functools import lru_cache
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, create_model

from smartup.catalog import compute_operation_contract_hash
from smartup.contracts import validate_request_contract, validate_response_contract
from smartup.models import FieldSummary, OperationSpec
from smartup.sdk.errors import RequestValidationError, ResponseValidationError
from smartup.security import frame_untrusted_payload


class ContractValidationMode(StrEnum):
    """Distinguishes observation-tolerant parsing from strict verified contract checks."""

    PERMISSIVE_OBSERVATION = "permissive_observation"
    STRICT_VERIFIED = "strict_verified"


@dataclass(frozen=True)
class FieldContractMeta:
    """Authoritative field semantics preserving unknown presence independently of optionality."""

    path: str
    documented_type: str
    required_presence: str
    nullable: bool | None
    empty_string_accepted: bool | str | None
    provenance: str | None
    verification_confidence: str | None
    wire_variants: tuple[str, ...] = ()
    normalized_business_type: str | None = None
    enum: tuple[str, ...] = ()
    precision: str | None = None
    ignored_by_server: bool | None = None


@dataclass(frozen=True)
class ParsedContractResult:
    """Separates trusted contract fields from framed unexpected/unverified diagnostics."""

    operation_id: str
    mode: ContractValidationMode
    envelope_valid: bool
    field_contract_available: bool
    field_contract_valid: bool | None
    validated_envelope: dict[str, Any]
    validated_rows: tuple[dict[str, Any], ...]
    raw_rows: tuple[dict[str, Any], ...] = ()
    unexpected_envelope_fields: dict[str, Any] = field(default_factory=dict)
    unexpected_row_fields: tuple[dict[str, Any], ...] = ()
    unknown_presence_fields: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()


def flatten_field_metadata(
    fields: list[FieldSummary],
    prefix: str = "",
) -> list[FieldContractMeta]:
    """Flatten hierarchical FieldSummary tree without modifying unknown presence states."""
    out: list[FieldContractMeta] = []
    for f in fields:
        path = f"{prefix}.{f.name}" if prefix else f.name
        out.append(
            FieldContractMeta(
                path=path,
                documented_type=f.type,
                required_presence=f.presence or f.required,
                nullable=f.nullable,
                empty_string_accepted=f.empty_string_accepted,
                provenance=f.provenance,
                verification_confidence=f.verification_confidence,
                wire_variants=tuple(f.wire_spec.supported_wire_variants) if f.wire_spec else (),
                normalized_business_type=(
                    f.wire_spec.normalized_business_type if f.wire_spec else None
                ),
                enum=tuple(f.enum) if f.enum else (),
                precision=f.precision or (f.wire_spec.precision if f.wire_spec else None),
                ignored_by_server=f.ignored_by_server,
            )
        )
        if f.children:
            out.extend(flatten_field_metadata(f.children, path))
    return out


def _safe_attr_name(name: str, used: set[str]) -> str:
    candidate = re.sub(r"[^a-zA-Z0-9_]", "_", name)
    if not candidate or candidate[0].isdigit() or keyword.iskeyword(candidate):
        candidate = f"f_{candidate}"
    if candidate.startswith("model_"):
        candidate = f"field_{candidate}"
    base = candidate
    idx = 2
    while candidate in used:
        candidate = f"{base}_{idx}"
        idx += 1
    used.add(candidate)
    return candidate


def _annotation_for_field(
    spec: FieldSummary,
    *,
    prefix: str,
    strict: bool,
) -> Any:
    ftype = spec.type.strip().lower()
    wire_variants = set(spec.wire_spec.supported_wire_variants) if spec.wire_spec else set()

    if ftype == "object":
        if spec.children:
            return _compile_object_model(
                f"{prefix}_{spec.name}_Obj",
                spec.children,
                strict=strict,
                allow_extra=not strict,
            )
        return dict[str, Any]

    if ftype == "array":
        if spec.children:
            child_m = _compile_object_model(
                f"{prefix}_{spec.name}_Item",
                spec.children,
                strict=strict,
                allow_extra=not strict,
            )
            return list[child_m]  # type: ignore[valid-type]
        if spec.items is not None:
            inner = _annotation_for_field(spec.items, prefix=f"{prefix}_{spec.name}", strict=strict)
            return list[inner]  # type: ignore[valid-type]
        return list[Any]

    if ftype in ("array of numbers", "number array"):
        return list[int | float | str]
    if ftype in ("array of string", "string array"):
        return list[str]
    if ftype == "integer":
        return int | str if "numeric_string" in wire_variants else int
    if ftype in ("number", "decimal"):
        return int | float | str
    if ftype == "boolean":
        return bool | str
    if wire_variants & {"integer", "number", "decimal"}:
        return int | float | str
    return str


def _compile_object_model(
    model_name: str,
    fields: list[FieldSummary],
    *,
    strict: bool,
    allow_extra: bool,
) -> type[BaseModel]:
    used_attrs: set[str] = set()
    field_defs: dict[str, Any] = {}
    for spec in fields:
        attr = _safe_attr_name(spec.name, used_attrs)
        base_ann = _annotation_for_field(spec, prefix=model_name, strict=strict)
        nullable = spec.nullable is not False
        ann: Any = (base_ann | None) if nullable else base_ann
        is_required = spec.required == "required"
        extra_meta = {
            "wire_name": spec.name,
            "smartup_presence": spec.presence or spec.required,
            "nullable": spec.nullable,
            "empty_string_accepted": spec.empty_string_accepted,
            "provenance": spec.provenance,
            "verification_confidence": spec.verification_confidence,
            "enum": spec.enum,
            "precision": spec.precision,
        }
        field_kwargs: dict[str, Any] = {
            "alias": spec.name if attr != spec.name else None,
            "json_schema_extra": extra_meta,
        }
        if is_required:
            req_kw = {k: v for k, v in field_kwargs.items() if v is not None}
            field_defs[attr] = (ann, Field(..., **req_kw))
        else:
            field_defs[attr] = (
                ann,
                Field(default=None, **{k: v for k, v in field_kwargs.items() if v is not None}),
            )

    cfg = ConfigDict(
        extra="forbid" if not allow_extra else "allow",
        populate_by_name=True,
    )
    clean_name = re.sub(r"[^a-zA-Z0-9_]", "_", model_name)
    return create_model(clean_name, __config__=cfg, **field_defs)


@lru_cache(maxsize=256)
def _cached_models(
    op_id: str,
    op_hash: str,
    mode: ContractValidationMode,
    fields_json: str,
    pk: str | None,
    is_request: bool,
) -> type[BaseModel]:
    from smartup.models import FieldSummary as _FS

    raw_fields = [_FS.model_validate(item) for item in __import__("json").loads(fields_json)]
    strict = mode == ContractValidationMode.STRICT_VERIFIED
    suffix = "Req" if is_request else "RespRow"
    if not is_request and pk:
        for f in raw_fields:
            if f.name == pk:
                item_kids = f.items.children if f.items and f.items.children else []
                row_fields = f.children or item_kids
                return _compile_object_model(
                    f"{op_id}_{mode.value}_{suffix}",
                    row_fields,
                    strict=strict,
                    allow_extra=not strict,
                )
    return _compile_object_model(
        f"{op_id}_{mode.value}_{suffix}",
        raw_fields,
        strict=strict,
        allow_extra=not strict,
    )


def get_request_model(
    operation: OperationSpec,
    *,
    mode: ContractValidationMode = ContractValidationMode.PERMISSIVE_OBSERVATION,
) -> type[BaseModel]:
    """Return deterministic Pydantic v2 request model preserving provenance & unknown metadata."""
    import json

    op_hash = compute_operation_contract_hash(operation)
    fields_json = json.dumps(
        [f.model_dump(mode="json") for f in operation.request_schema.fields],
        sort_keys=True,
    )
    return _cached_models(operation.id, op_hash, mode, fields_json, None, True)


def get_response_row_model(
    operation: OperationSpec,
    *,
    mode: ContractValidationMode = ContractValidationMode.PERMISSIVE_OBSERVATION,
) -> type[BaseModel]:
    """Return deterministic Pydantic v2 response row model without dropping unknown states."""
    import json

    op_hash = compute_operation_contract_hash(operation)
    fields_json = json.dumps(
        [f.model_dump(mode="json") for f in operation.response_schema.fields],
        sort_keys=True,
    )
    return _cached_models(
        operation.id,
        op_hash,
        mode,
        fields_json,
        operation.response_schema.primary_collection_key,
        False,
    )


def validate_and_parse_request(
    operation: OperationSpec,
    payload: Any,
    *,
    mode: ContractValidationMode = ContractValidationMode.STRICT_VERIFIED,
) -> Any:
    """Validate request payload hierarchically, raising RequestValidationError on failures."""
    strict = mode == ContractValidationMode.STRICT_VERIFIED
    errors = validate_request_contract(
        operation,
        payload,
        strict_string_lengths=strict,
        strict_nullability=strict,
    )
    if errors:
        raise RequestValidationError(
            f"Request contract failed for '{operation.id}' ({len(errors)} error(s))",
            operation_id=operation.id,
            details={"validation_errors": errors[:20]},
        )
    return payload


def _known_row_field_names(operation: OperationSpec) -> tuple[set[str], tuple[str, ...]]:
    pk = operation.response_schema.primary_collection_key
    row_specs: list[FieldSummary] = []
    if pk:
        for f in operation.response_schema.fields:
            if f.name == pk:
                row_specs = f.children or (f.items.children if f.items and f.items.children else [])
                break
    else:
        row_specs = operation.response_schema.fields
    known = {f.name for f in row_specs}
    unknowns = tuple(
        f.name for f in row_specs if f.required == "unknown" or f.presence == "unknown"
    )
    return known, unknowns


def validate_and_parse_response(
    operation: OperationSpec,
    payload: Any,
    *,
    mode: ContractValidationMode = ContractValidationMode.PERMISSIVE_OBSERVATION,
) -> ParsedContractResult:
    """Validate response contract and isolate documented fields from unexpected extras."""
    strict = mode == ContractValidationMode.STRICT_VERIFIED
    report = validate_response_contract(
        operation,
        payload,
        strict_string_lengths=strict,
        strict_nullability=strict,
    )
    if not report.envelope_valid or (strict and report.field_contract_valid is False):
        raise ResponseValidationError(
            f"Response contract failed for '{operation.id}' ({len(report.errors)} error(s))",
            operation_id=operation.id,
            details={"validation_errors": report.errors[:20]},
        )

    if not isinstance(payload, Mapping):
        raise ResponseValidationError(
            f"Response root for '{operation.id}' must be a JSON object",
            operation_id=operation.id,
        )

    pk = operation.response_schema.primary_collection_key
    doc_env_keys = set(operation.response_schema.envelope_keys) | {
        f.name for f in operation.response_schema.fields
    }
    if pk:
        doc_env_keys.add(pk)

    validated_env: dict[str, Any] = {}
    unexpected_env: dict[str, Any] = {}
    for k, v in payload.items():
        if k == pk:
            continue
        if k in doc_env_keys or k in ("meta", "limits", "count"):
            validated_env[str(k)] = v
        else:
            unexpected_env[str(k)] = frame_untrusted_payload(v)["data"]

    if strict and unexpected_env:
        raise ResponseValidationError(
            f"Strict verified mode rejected unexpected envelope keys for '{operation.id}'",
            operation_id=operation.id,
            details={"unexpected_envelope_keys": sorted(unexpected_env)},
        )

    known_row_keys, unknown_pres = _known_row_field_names(operation)
    validated_rows: list[dict[str, Any]] = []
    preserved_raw_rows: list[dict[str, Any]] = []
    unexpected_rows: list[dict[str, Any]] = []

    raw_rows: list[Any]
    if pk is not None:
        raw_collection = payload.get(pk)
        raw_rows = raw_collection if isinstance(raw_collection, list) else []
    else:
        raw_rows = [dict(payload)]

    for row in raw_rows:
        if not isinstance(row, Mapping):
            continue
        raw_dict = dict(row)
        preserved_raw_rows.append(raw_dict)
        if not known_row_keys:
            validated_rows.append(raw_dict)
            unexpected_rows.append({})
            continue
        known_part: dict[str, Any] = {}
        extra_part: dict[str, Any] = {}
        for rk, rv in row.items():
            if rk in known_row_keys:
                known_part[str(rk)] = rv
            else:
                extra_part[str(rk)] = frame_untrusted_payload(rv)["data"]
        if strict and extra_part:
            raise ResponseValidationError(
                f"Strict verified mode rejected unexpected row keys for '{operation.id}'",
                operation_id=operation.id,
                details={"unexpected_row_keys": sorted(extra_part)},
            )
        validated_rows.append(known_part)
        unexpected_rows.append(extra_part)

    return ParsedContractResult(
        operation_id=operation.id,
        mode=mode,
        envelope_valid=report.envelope_valid,
        field_contract_available=report.field_contract_available,
        field_contract_valid=report.field_contract_valid,
        validated_envelope=validated_env,
        validated_rows=tuple(validated_rows),
        raw_rows=tuple(preserved_raw_rows),
        unexpected_envelope_fields=unexpected_env,
        unexpected_row_fields=tuple(unexpected_rows),
        unknown_presence_fields=unknown_pres,
        errors=tuple(report.errors),
    )
