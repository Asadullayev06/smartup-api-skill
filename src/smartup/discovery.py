"""Offline multilingual API discovery and compact index generation for SmartUp."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from smartup.models import CatalogDocument, FieldSummary, OperationSpec

# Curated multilingual terminology index (English, Russian, Uzbek).
# Expands user search tokens into SmartUp catalog domain terms without vendor prose.
MULTILINGUAL_SYNONYMS: dict[str, tuple[str, ...]] = {
    "order": ("order", "deal", "tdeal", "zakaz", "заказ", "buyurtma", "sdelka", "сделка"),
    "product": (
        "product",
        "inventory",
        "sku",
        "goods",
        "tovar",
        "товар",
        "товары",
        "номенклатура",
        "mahsulot",
        "tovarlar",
    ),
    "price": ("price", "price_type", "cena", "цена", "прайс", "цены", "narx", "narxlar"),
    "discount": (
        "action",
        "bonus",
        "margin",
        "discount",
        "promo",
        "akciya",
        "акция",
        "скидка",
        "skidka",
        "chegirma",
        "aksiya",
    ),
    "warehouse": ("warehouse", "mkw", "sklad", "склад", "склады", "ombor", "omborxona"),
    "stock": (
        "balance",
        "stock",
        "ostatok",
        "остаток",
        "остатки",
        "баланс",
        "qoldiq",
        "zaxira",
    ),
    "customer": (
        "person",
        "legal_person",
        "natural_person",
        "client",
        "kontragent",
        "контрагент",
        "клиент",
        "клиенты",
        "mijoz",
        "mijozlar",
        "xaridor",
    ),
    "contract": ("contract", "dogovor", "договор", "договоры", "shartnoma", "bitim"),
    "payment": (
        "cashin",
        "payment",
        "oplata",
        "оплата",
        "платеж",
        "платежи",
        "tolov",
        "to'lov",
        "pul",
    ),
    "debt": (
        "reconciliation",
        "debt",
        "receivable",
        "dolg",
        "долг",
        "сверка",
        "акт",
        "qarz",
        "qarzdorlik",
        "solishtirma",
    ),
    "cash": ("cash", "kassa", "касса", "наличные", "naqd"),
    "bank": ("bank", "bank_statements", "scheta", "банк", "выписка", "hisob"),
    "return": ("return", "vozvrat", "возврат", "qaytarish", "qaytish", "otkaz"),
    "logistics": (
        "logistics",
        "trip",
        "delivery",
        "expeditor",
        "logistik",
        "логистика",
        "рейс",
        "доставка",
        "yetkazib",
        "logistika",
    ),
    "visit": ("visit", "vizit", "визит", "визиты", "tashrif", "tashriflar"),
    "merchandising": (
        "merchandising",
        "display",
        "planogram",
        "shelf",
        "price_tag",
        "merchendayzing",
        "мерчендайзинг",
        "полка",
        "ценник",
        "vitrina",
        "rasta",
    ),
    "equipment": ("equipment", "oborudovanie", "оборудование", "uskuna", "jihoz"),
    "movement": (
        "movement",
        "transfer",
        "peremeshenie",
        "перемещение",
        "kochirish",
        "ko'chirish",
    ),
    "purchase": (
        "purchase",
        "receipts",
        "supplier",
        "zakupka",
        "закупка",
        "поступление",
        "приход",
        "xarid",
        "kirim",
    ),
    "stocktaking": (
        "stocktaking",
        "inventarizaciya",
        "инвентаризация",
        "переучет",
        "sanoq",
        "inventarizatsiya",
    ),
    "writeoff": ("write_off", "spisanie", "списание", "hisobdan", "chiqarish"),
    "marking": ("marking", "datamatrix", "disaggregation", "markirovka", "маркировка", "kodi"),
    "staff": (
        "robot",
        "staff",
        "manager",
        "agent",
        "sotrudnik",
        "сотрудник",
        "агент",
        "торговый",
        "xodim",
        "agentlar",
    ),
    "branch": ("filial", "subfilial", "room", "workspace", "филиал", "территория", "hudud"),
    "payroll": ("payroll", "zarplata", "зарплата", "maosh", "ish"),
    "manufacturing": (
        "manufacture",
        "manufacturing",
        "proizvodstvo",
        "производство",
        "ishlab",
    ),
}

_TOKEN_RE = re.compile(r"[0-9A-Za-zА-Яа-яЁёЎўҚқҒғҲҳ'_]+")

# Build reverse lookup token -> canonical concept tags
_TERM_TO_CONCEPTS: dict[str, set[str]] = defaultdict(set)
for _concept, _aliases in MULTILINGUAL_SYNONYMS.items():
    _TERM_TO_CONCEPTS[_concept].add(_concept)
    for _alias in _aliases:
        for _tok in _TOKEN_RE.findall(_alias.lower()):
            _TERM_TO_CONCEPTS[_tok].add(_concept)


@dataclass(frozen=True)
class DiscoveryHit:
    """Ranked SmartUp API operation search match."""

    operation: OperationSpec
    score: int
    matched_terms: tuple[str, ...]


def _normalize_tokens(text: str) -> list[str]:
    cleaned = text.lower().replace("'", "").replace("’", "")
    raw_tokens = _TOKEN_RE.findall(cleaned)
    tokens: list[str] = []
    for tok in raw_tokens:
        for part in tok.split("_"):
            if part:
                tokens.append(part)
        if "_" in tok:
            tokens.append(tok)
    return tokens


def _expand_query_terms(query: str) -> tuple[list[str], set[str]]:
    tokens = _normalize_tokens(query)
    concepts: set[str] = set()
    for tok in tokens:
        if tok in _TERM_TO_CONCEPTS:
            concepts |= _TERM_TO_CONCEPTS[tok]
            continue
        for alias, alias_concepts in _TERM_TO_CONCEPTS.items():
            if len(tok) >= 4 and (alias.startswith(tok) or tok.startswith(alias)):
                concepts |= alias_concepts
    return tokens, concepts


def _collect_field_names(fields: list[FieldSummary], limit: int = 80) -> list[str]:
    names: list[str] = []

    def _walk(items: list[FieldSummary]) -> None:
        for item in items:
            if len(names) >= limit:
                return
            names.append(item.name)
            if item.children:
                _walk(item.children)

    _walk(fields)
    return names


def _build_searchable_blob(op: OperationSpec) -> tuple[str, set[str]]:
    parts = [
        op.id,
        op.title,
        op.module,
        op.official_group,
        op.business_purpose,
        op.path,
        op.api_version.value,
        op.risk.value,
        " ".join(op.required_parameters),
        " ".join(op.optional_parameters),
        " ".join(_collect_field_names(op.request_schema.fields, limit=40)),
        " ".join(_collect_field_names(op.response_schema.fields, limit=40)),
    ]
    blob = " ".join(parts).lower()
    blob_tokens = set(_normalize_tokens(blob))
    return blob, blob_tokens


def _concept_keywords_for_op(op: OperationSpec) -> list[str]:
    blob, blob_tokens = _build_searchable_blob(op)
    tags: list[str] = []
    for concept, aliases in sorted(MULTILINGUAL_SYNONYMS.items()):
        for alias in aliases:
            a_norm = alias.lower().replace("'", "")
            if a_norm in blob or a_norm in blob_tokens:
                tags.append(concept)
                break
    return tags


def search_operations(
    catalog: CatalogDocument,
    *,
    query: str | None = None,
    module: str | None = None,
    risk: str | None = None,
    api_version: str | None = None,
    include_unsupported: bool = False,
    limit: int = 25,
) -> list[DiscoveryHit]:
    """Search and filter SmartUp operations offline with EN/RU/UZ support."""
    query_tokens, query_concepts = _expand_query_terms(query or "")
    q_lower = (query or "").strip().lower()

    hits: list[DiscoveryHit] = []
    for op in catalog.operations:
        if not include_unsupported and op.verification_status.value == "unsupported":
            continue
        if module and op.module.lower() != module.lower():
            continue
        if risk and op.risk.value.lower() != risk.lower():
            continue
        if api_version and op.api_version.value.lower() != api_version.lower():
            continue

        if not q_lower:
            hits.append(DiscoveryHit(operation=op, score=1, matched_terms=()))
            continue

        blob, blob_tokens = _build_searchable_blob(op)
        id_lower = op.id.lower()
        id_tokens = set(_normalize_tokens(op.id))
        title_tokens = set(_normalize_tokens(op.title))
        group_tokens = set(_normalize_tokens(f"{op.module} {op.official_group}"))
        purpose_tokens = set(_normalize_tokens(op.business_purpose))
        identity_tokens = id_tokens | title_tokens | group_tokens

        score = 0
        matched: list[str] = []

        if q_lower == id_lower:
            score += 100
            matched.append(op.id)
        elif q_lower in id_lower:
            score += 45
            matched.append(op.id)
        if q_lower in op.path.lower():
            score += 35
            matched.append(op.path)

        for tok in query_tokens:
            if tok in id_tokens:
                score += 28
                matched.append(tok)
            elif tok in id_lower:
                score += 22
                matched.append(tok)
            elif tok in title_tokens:
                score += 20
                matched.append(tok)
            elif tok in group_tokens:
                score += 16
                matched.append(tok)
            elif tok in purpose_tokens:
                score += 12
                matched.append(tok)
            elif tok in blob_tokens:
                score += 6
                matched.append(tok)
            elif tok in blob:
                score += 4
                matched.append(tok)

        for concept in query_concepts:
            best_bonus = 0
            best_alias = ""
            for alias in MULTILINGUAL_SYNONYMS[concept]:
                if not alias.isascii():
                    continue
                if alias in id_tokens or alias in id_lower:
                    if best_bonus < 26:
                        best_bonus, best_alias = 26, alias
                elif alias in identity_tokens:
                    if best_bonus < 22:
                        best_bonus, best_alias = 22, alias
                elif alias in purpose_tokens:
                    if best_bonus < 15:
                        best_bonus, best_alias = 15, alias
                elif alias in blob_tokens and best_bonus < 8:
                    best_bonus, best_alias = 8, alias
            if best_bonus > 0:
                score += best_bonus
                matched.append(f"{concept}:{best_alias}")

        if score > 0:
            dedup = tuple(dict.fromkeys(matched))
            hits.append(DiscoveryHit(operation=op, score=score, matched_terms=dedup))

    hits.sort(
        key=lambda h: (
            -h.score,
            0 if h.operation.risk.value == "read" else 1,
            h.operation.id,
        )
    )
    return hits[:limit]


def find_related_operations(
    catalog: CatalogDocument, operation_id: str, limit: int = 8
) -> list[OperationSpec]:
    """Find closely related read/write/status operations for a given operation."""
    target = next((op for op in catalog.operations if op.id == operation_id), None)
    if target is None:
        return []

    stem = re.sub(
        r"^(v2_|v3_)|(_export|_import|_list|_delete|_status_change|_change_status|_two)$",
        "",
        target.id,
    )
    scored: list[tuple[int, OperationSpec]] = []
    for op in catalog.operations:
        if op.id == target.id:
            continue
        score = 0
        if op.module == target.module:
            score += 20
        if op.official_group == target.official_group:
            score += 15
        if stem and len(stem) >= 4 and stem in op.id:
            score += 50
        if score > 0:
            scored.append((score, op))

    scored.sort(key=lambda item: (-item[0], item[1].id))
    return [op for _, op in scored[:limit]]


def _summarize_fields(
    fields: list[FieldSummary], max_depth: int | None = None
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []

    def _walk(items: list[FieldSummary], prefix: str, depth: int) -> None:
        for f in items:
            dotted = f"{prefix}.{f.name}" if prefix else f.name
            entry: dict[str, Any] = {
                "path": dotted,
                "type": f.type,
                "required": f.required,
                "presence": f.presence or f.required,
                "nullable": f.nullable,
                "provenance": f.provenance,
                "confidence": f.verification_confidence,
            }
            if f.enum:
                entry["enum"] = f.enum
            if f.wire_spec:
                entry["documented_wire_type"] = f.wire_spec.documented_type
                if f.wire_spec.observed_wire_type:
                    entry["observed_wire_type"] = f.wire_spec.observed_wire_type
                if f.wire_spec.supported_wire_variants:
                    entry["wire_variants"] = f.wire_spec.supported_wire_variants
            if f.notes:
                entry["notes"] = f.notes
            result.append(entry)
            if f.children and (max_depth is None or depth < max_depth):
                _walk(f.children, dotted, depth + 1)

    _walk(fields, "", 0)
    return result


def format_operation_contract(
    catalog: CatalogDocument,
    operation_id: str,
    *,
    coverage_entry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return full structured offline contract, provenance, wire types, and evidence (F45)."""
    op = next((o for o in catalog.operations if o.id == operation_id), None)
    if op is None:
        raise KeyError(f"Unknown SmartUp operation: {operation_id}")

    related = [r.id for r in find_related_operations(catalog, operation_id)]
    latest_ev = (
        op.verification_evidence[-1].model_dump(mode="json") if op.verification_evidence else None
    )
    unresolved_notes = list(op.request_schema.unknown_semantics_notes or []) + list(
        op.response_schema.unknown_semantics_notes or []
    )

    return {
        "id": op.id,
        "title": op.title,
        "module": op.module,
        "official_group": op.official_group,
        "business_purpose": op.business_purpose,
        "method": op.http_method,
        "path": op.path,
        "api_version": op.api_version.value,
        "risk": op.risk.value,
        "enabled": op.enabled,
        "verification_status": op.verification_status.value,
        "official_verified": op.official_verified,
        "live_verified": op.live_verified,
        "official_origin_badge": op.official_origin_badge,
        "required_headers": op.required_authentication.headers,
        "auth_scheme": op.required_authentication.scheme,
        "required_permissions": op.required_permissions,
        "required_parameters": op.required_parameters,
        "optional_parameters": op.optional_parameters,
        "pagination": op.pagination.model_dump(mode="json"),
        "date_time_formats": op.date_time_formats,
        "rate_limits": op.rate_limits,
        "error_codes": op.error_codes,
        "application_errors": op.application_errors,
        "organizational_scope": op.organizational_scope,
        "limitations": op.limitations,
        "evidence_limitations": (
            "All operations remain enabled=False; historical observations (if any) are "
            "unconfirmed for runtime activation pending org-isolation & F36 review."
            if not op.live_verified
            else op.limitations
        ),
        "request_fields": _summarize_fields(op.request_schema.fields, max_depth=None),
        "response_fields": _summarize_fields(op.response_schema.fields, max_depth=None),
        "response_envelope_keys": op.response_schema.envelope_keys,
        "primary_collection_key": op.response_schema.primary_collection_key,
        "has_limits_object": op.response_schema.has_limits_object,
        "unresolved_ambiguities": unresolved_notes,
        "latest_verification_evidence": latest_ev,
        "coverage": coverage_entry,
        "related_operations": related,
    }


def build_operation_index(
    catalog: CatalogDocument,
    coverage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate compact multilingual operation index without duplicating schema trees."""
    cov_by_id: dict[str, dict[str, Any]] = {}
    if coverage and isinstance(coverage.get("operations"), list):
        cov_by_id = {
            str(entry["operation_id"]): entry
            for entry in coverage["operations"]
            if isinstance(entry, dict) and "operation_id" in entry
        }

    records: list[dict[str, Any]] = []
    for op in catalog.operations:
        cov = cov_by_id.get(op.id, {})
        records.append(
            {
                "id": op.id,
                "title": op.title,
                "module": op.module,
                "official_group": op.official_group,
                "business_purpose": op.business_purpose,
                "path": op.path,
                "method": op.http_method,
                "api_version": op.api_version.value,
                "risk": op.risk.value,
                "verification_status": op.verification_status.value,
                "enabled": op.enabled,
                "required_headers": op.required_authentication.headers,
                "required_parameters": op.required_parameters,
                "optional_parameters": op.optional_parameters[:15],
                "pagination_mode": op.pagination.mode,
                "date_time_formats": op.date_time_formats,
                "primary_collection_key": op.response_schema.primary_collection_key,
                "has_limits_object": op.response_schema.has_limits_object,
                "limitations": op.limitations,
                "unresolved_ambiguities_count": cov.get("unresolved_ambiguities_count", 0),
                "concepts": _concept_keywords_for_op(op),
                "related_operations": [
                    r.id for r in find_related_operations(catalog, op.id, limit=5)
                ],
            }
        )

    return {
        "schema_version": 1,
        "catalog_version": catalog.catalog_version,
        "official_docs_release": catalog.official_docs_release,
        "total_operations": len(records),
        "multilingual_synonyms": {k: list(v) for k, v in sorted(MULTILINGUAL_SYNONYMS.items())},
        "operations": records,
    }


def render_module_reference_markdown(catalog: CatalogDocument, module: str) -> str:
    """Render compact progressive-disclosure Markdown index for a single catalog module."""
    ops = [op for op in catalog.operations if op.module == module]
    lines = [
        f"# SmartUp API Module Reference: `{module}`",
        "",
        f"Generated from `catalog/catalog.json` "
        f"(`{len(ops)}` operations, all HTTP `POST`, `enabled: false`).",
        "Use `scripts/search_api.py --show <operation_id>` for full field schemas.",
        "",
        "| Operation ID | Risk | Gen | Path | Pagination | Status | Key Params |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for op in sorted(ops, key=lambda o: (0 if o.risk.value == "read" else 1, o.id)):
        params = op.required_parameters or op.optional_parameters[:4]
        param_str = ", ".join(f"`{p}`" for p in params[:4]) or "—"
        lines.append(
            f"| `{op.id}` | `{op.risk.value}` | `{op.api_version.value}` | `{op.path}` | "
            f"`{op.pagination.mode}` | `{op.verification_status.value}` | {param_str} |"
        )
    lines.append("")
    return "\n".join(lines)


def write_module_references(catalog: CatalogDocument, output_dir: Path) -> list[Path]:
    """Write per-module progressive-disclosure Markdown summaries cleanly."""
    output_dir.mkdir(parents=True, exist_ok=True)
    modules = sorted({op.module for op in catalog.operations})
    written: list[Path] = []
    index_lines = [
        "# Module-Specific API Reference Indexes",
        "",
        "Generated from `catalog/catalog.json` without duplicating full field trees.",
        "",
        "| Module | Operations | Reads | Writes/Destructive | Reference |",
        "| --- | ---: | ---: | ---: | --- |",
    ]
    for mod in modules:
        mod_ops = [op for op in catalog.operations if op.module == mod]
        reads = sum(1 for o in mod_ops if o.risk.value == "read")
        writes = len(mod_ops) - reads
        target = output_dir / f"{mod}.md"
        target.write_text(render_module_reference_markdown(catalog, mod), encoding="utf-8")
        written.append(target)
        index_lines.append(
            f"| `{mod}` | {len(mod_ops)} | {reads} | {writes} | [{mod}.md]({mod}.md) |"
        )
    index_lines.append("")
    idx = output_dir / "README.md"
    idx.write_text("\n".join(index_lines), encoding="utf-8")
    written.append(idx)
    return written


def load_operation_index(path: Path) -> dict[str, Any]:
    """Load a compact operation index JSON artifact cleanly."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("operations"), list):
        raise ValueError(f"Invalid operation index file: {path}")
    return data
