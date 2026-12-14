"""Standalone credential-free offline SmartUp API search & inspection CLI (F45).

Implements lazy progressive disclosure using Python 3.12+ standard library only:
- Searching (--query/--module/--risk/--api-version/--related) loads ONLY compact
  `assets/operation_index.json`.
- Detailed contract inspection (--show <op_id>) lazily loads ONLY the full operation
  definition from `assets/operations/<op_id>.json` (or `--catalog` when provided),
  displaying nested request/response fields, requirements, provenance, wire types,
  unresolved ambiguities, verification status, and evidence limitations.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

_TOKEN_RE = re.compile(r"[0-9A-Za-zА-Яа-яЁёЎўҚқҒғҲҳ'_]+")


def _skill_dir() -> Path:
    return Path(__file__).resolve().parent.parent


def _default_index_path() -> Path:
    skill_dir = _skill_dir()
    idx = skill_dir / "assets" / "operation_index.json"
    if idx.exists():
        return idx
    return skill_dir / "assets" / "catalog.json"


def _tokenize(text: str) -> list[str]:
    cleaned = text.lower().replace("'", "").replace("’", "")
    out: list[str] = []
    for tok in _TOKEN_RE.findall(cleaned):
        for part in tok.split("_"):
            if part:
                out.append(part)
        if "_" in tok:
            out.append(tok)
    return out


def _expand_concepts(query: str, synonyms: dict[str, list[str]]) -> tuple[list[str], set[str]]:
    tokens = _tokenize(query)
    concepts: set[str] = set()
    for tok in tokens:
        for concept, aliases in synonyms.items():
            if (
                tok == concept
                or any(tok == a.lower().replace("'", "") for a in aliases)
                or (
                    len(tok) >= 4
                    and any(
                        a.lower().replace("'", "").startswith(tok)
                        or tok.startswith(a.lower().replace("'", ""))
                        for a in aliases
                    )
                )
            ):
                concepts.add(concept)
    return tokens, concepts


def search_records(
    records: list[dict[str, Any]],
    synonyms: dict[str, list[str]],
    *,
    query: str | None = None,
    module: str | None = None,
    risk: str | None = None,
    api_version: str | None = None,
    include_unsupported: bool = False,
    limit: int = 20,
) -> list[dict[str, Any]]:
    q_tokens, q_concepts = _expand_concepts(query or "", synonyms)
    q_lower = (query or "").strip().lower()

    scored: list[tuple[int, dict[str, Any]]] = []
    for rec in records:
        if not include_unsupported and rec.get("verification_status") == "unsupported":
            continue
        if module and str(rec.get("module", "")).lower() != module.lower():
            continue
        if risk and str(rec.get("risk", "")).lower() != risk.lower():
            continue
        if api_version and str(rec.get("api_version", "")).lower() != api_version.lower():
            continue

        if not q_lower:
            scored.append((1, rec))
            continue

        op_id = str(rec.get("id", "")).lower()
        op_title = str(rec.get("title", ""))
        op_group = f"{rec.get('module', '')} {rec.get('official_group', '')}"
        op_purpose = str(rec.get("business_purpose", ""))
        op_path = str(rec.get("path", "")).lower()

        id_tokens = set(_tokenize(op_id))
        title_tokens = set(_tokenize(op_title))
        group_tokens = set(_tokenize(op_group))
        purpose_tokens = set(_tokenize(op_purpose))
        identity_tokens = id_tokens | title_tokens | group_tokens

        blob_parts = [
            op_id,
            op_title,
            op_group,
            op_purpose,
            op_path,
            " ".join(rec.get("required_parameters", []) or []),
            " ".join(rec.get("optional_parameters", []) or []),
            " ".join(rec.get("concepts", []) or []),
        ]
        blob = " ".join(blob_parts).lower()
        blob_tokens = set(_tokenize(blob))
        score = 0

        if q_lower == op_id:
            score += 100
        elif q_lower in op_id:
            score += 45
        if q_lower in op_path:
            score += 35

        for tok in q_tokens:
            if tok in id_tokens:
                score += 28
            elif tok in op_id:
                score += 22
            elif tok in title_tokens:
                score += 20
            elif tok in group_tokens:
                score += 16
            elif tok in purpose_tokens:
                score += 12
            elif tok in blob_tokens:
                score += 6
            elif tok in blob:
                score += 4

        rec_concepts = set(rec.get("concepts", []) or [])
        for concept in q_concepts:
            best_bonus = 0
            for alias in synonyms.get(concept, []):
                if not alias.isascii():
                    continue
                if alias in id_tokens or alias in op_id:
                    best_bonus = max(best_bonus, 26)
                elif alias in identity_tokens:
                    best_bonus = max(best_bonus, 22)
                elif alias in purpose_tokens:
                    best_bonus = max(best_bonus, 15)
                elif alias in blob_tokens:
                    best_bonus = max(best_bonus, 8)
            if best_bonus == 0 and concept in rec_concepts:
                best_bonus = 8
            score += best_bonus

        if score > 0:
            scored.append((score, rec))

    scored.sort(
        key=lambda item: (-item[0], 0 if item[1].get("risk") == "read" else 1, item[1]["id"])
    )
    return [rec for _, rec in scored[:limit]]


def _flatten_raw_schema_fields(
    fields: list[dict[str, Any]], prefix: str = ""
) -> list[dict[str, Any]]:
    """Convert raw catalog.json hierarchical fields to format_operation_contract parity."""
    out: list[dict[str, Any]] = []
    for f in fields:
        dotted = f"{prefix}.{f['name']}" if prefix else str(f["name"])
        entry: dict[str, Any] = {
            "path": dotted,
            "type": f.get("type"),
            "required": f.get("required"),
            "presence": f.get("presence") or f.get("required"),
            "nullable": f.get("nullable"),
            "provenance": f.get("provenance"),
            "confidence": f.get("verification_confidence"),
        }
        if f.get("enum"):
            entry["enum"] = f["enum"]
        ws = f.get("wire_spec")
        if isinstance(ws, dict):
            entry["documented_wire_type"] = ws.get("documented_type")
            if ws.get("observed_wire_type"):
                entry["observed_wire_type"] = ws["observed_wire_type"]
            if ws.get("supported_wire_variants"):
                entry["wire_variants"] = ws["supported_wire_variants"]
        if f.get("notes"):
            entry["notes"] = f["notes"]
        out.append(entry)
        if f.get("children"):
            out.extend(_flatten_raw_schema_fields(f["children"], dotted))
    return out


def load_lazy_operation_detail(
    operation_id: str,
    *,
    explicit_catalog: Path | None = None,
) -> dict[str, Any] | None:
    """Lazily load complete canonical operation contract on demand (F45)."""
    lazy_file = _skill_dir() / "assets" / "operations" / f"{operation_id}.json"
    if explicit_catalog is None and lazy_file.exists():
        return dict(json.loads(lazy_file.read_text(encoding="utf-8")))

    candidates: list[Path] = []
    if explicit_catalog is not None:
        candidates.append(explicit_catalog)
    repo_cat = _skill_dir().parent.parent / "catalog" / "catalog.json"
    if repo_cat.exists():
        candidates.append(repo_cat)
    if lazy_file.exists():
        candidates.append(lazy_file)

    for cand in candidates:
        data = json.loads(cand.read_text(encoding="utf-8"))
        if "request_fields" in data and data.get("id") == operation_id:
            return dict(data)
        for op in data.get("operations", []):
            if op.get("id") == operation_id and "request_schema" in op:
                req_schema = op.get("request_schema", {})
                resp_schema = op.get("response_schema", {})
                ev_list = op.get("verification_evidence") or []
                return {
                    "id": op["id"],
                    "title": op.get("title"),
                    "module": op.get("module"),
                    "official_group": op.get("official_group"),
                    "business_purpose": op.get("business_purpose"),
                    "method": op.get("http_method") or op.get("method"),
                    "path": op["path"],
                    "api_version": op.get("api_version"),
                    "risk": op.get("risk"),
                    "enabled": op.get("enabled"),
                    "verification_status": op.get("verification_status"),
                    "official_verified": op.get("official_verified"),
                    "live_verified": op.get("live_verified"),
                    "official_origin_badge": op.get("official_origin_badge"),
                    "required_headers": (op.get("required_authentication") or {}).get(
                        "headers", {}
                    ),
                    "required_parameters": op.get("required_parameters", []),
                    "optional_parameters": op.get("optional_parameters", []),
                    "pagination": op.get("pagination"),
                    "date_time_formats": op.get("date_time_formats"),
                    "limitations": op.get("limitations"),
                    "evidence_limitations": (
                        "All operations remain enabled=False; historical observations are not "
                        "runtime-verified."
                    ),
                    "request_fields": _flatten_raw_schema_fields(req_schema.get("fields", [])),
                    "response_fields": _flatten_raw_schema_fields(resp_schema.get("fields", [])),
                    "response_envelope_keys": resp_schema.get("envelope_keys", []),
                    "primary_collection_key": resp_schema.get("primary_collection_key"),
                    "has_limits_object": resp_schema.get("has_limits_object"),
                    "unresolved_ambiguities": list(
                        req_schema.get("unknown_semantics_notes") or []
                    )
                    + list(resp_schema.get("unknown_semantics_notes") or []),
                    "latest_verification_evidence": ev_list[-1] if ev_list else None,
                    "related_operations": [],
                }
    return None


def _print_field_rows(title: str, rows: list[dict[str, Any]]) -> None:
    print(f"{title} ({len(rows)} field(s)):")
    for f in rows:
        req = f.get("required", "unknown")
        prov = f.get("provenance") or "unknown"
        wire = f.get("observed_wire_type") or f.get("documented_wire_type") or f.get("type")
        print(f"  - {f['path']} [{f.get('type')} | wire={wire} | req={req} | prov={prov}]")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Search and lazily inspect SmartUp API operations offline."
    )
    parser.add_argument(
        "--catalog",
        type=Path,
        default=None,
        help="Optional explicit catalog JSON override (defaults to lazy index + operations/)",
    )
    parser.add_argument("--query", "-q", type=str, help="Search keywords (EN/RU/UZ)")
    parser.add_argument("--module", "-m", type=str, help="Filter by module")
    parser.add_argument("--risk", "-r", choices=["read", "write", "destructive", "unknown"])
    parser.add_argument(
        "--api-version",
        choices=["classic", "v2-list", "v2-export", "v3", "unknown"],
    )
    parser.add_argument("--show", type=str, help="Lazily load full contract for one operation ID")
    parser.add_argument("--related", type=str, help="List related operations for one operation ID")
    parser.add_argument("--include-unsupported", action="store_true")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--json", action="store_true", help="Output JSON")
    args = parser.parse_args(argv)

    if args.show:
        detail = load_lazy_operation_detail(args.show, explicit_catalog=args.catalog)
        if detail is None:
            print(f"Operation not found: {args.show}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(detail, indent=2, ensure_ascii=False))
            return 0
        print(
            f"{detail['id']} [{detail.get('risk')} | "
            f"{detail.get('api_version')} | enabled={detail.get('enabled')}]"
        )
        print(f"Method/Path: {detail.get('method')} {detail['path']}")
        print(f"Module/Group: {detail.get('module')} / {detail.get('official_group', 'n/a')}")
        if detail.get("business_purpose"):
            print(f"Purpose: {detail['business_purpose']}")
        print(f"Headers: {detail.get('required_headers', {})}")
        print(f"Pagination: {detail.get('pagination')}")
        print(f"Date formats: {detail.get('date_time_formats')}")
        print(
            f"Status: {detail.get('verification_status')} | "
            f"Origin: {detail.get('official_origin_badge')} | "
            f"Live verified: {detail.get('live_verified')}"
        )
        print(f"Evidence limitations: {detail.get('evidence_limitations')}")
        print(f"Limitations: {detail.get('limitations')}")
        _print_field_rows("Request fields", detail.get("request_fields", []))
        _print_field_rows("Response fields", detail.get("response_fields", []))
        amb = detail.get("unresolved_ambiguities") or []
        print(f"Unresolved ambiguities ({len(amb)}): {amb[:5]}")
        if detail.get("related_operations"):
            print(f"Related: {detail['related_operations']}")
        return 0

    index_path = args.catalog or _default_index_path()
    idx_data = json.loads(index_path.read_text(encoding="utf-8"))
    records = idx_data.get("operations", [])
    synonyms = idx_data.get("multilingual_synonyms", {})
    by_id = {str(r["id"]): r for r in records}

    if args.related:
        rec = by_id.get(args.related)
        if rec is None:
            print(f"Operation not found: {args.related}", file=sys.stderr)
            return 2
        rel_ids = rec.get("related_operations") or [
            r["id"]
            for r in records
            if r["id"] != rec["id"] and r.get("module") == rec.get("module")
        ][:8]
        rel_recs = [by_id[rid] for rid in rel_ids if rid in by_id]
        if args.json:
            print(json.dumps(rel_recs, indent=2, ensure_ascii=False))
            return 0
        for rr in rel_recs:
            print(f"- {rr['id']} ({rr.get('risk')}, {rr.get('api_version')}): {rr['path']}")
        return 0

    matches = search_records(
        records,
        synonyms,
        query=args.query,
        module=args.module,
        risk=args.risk,
        api_version=args.api_version,
        include_unsupported=args.include_unsupported,
        limit=args.limit,
    )
    if args.json:
        out = [
            {
                "id": m["id"],
                "module": m.get("module"),
                "risk": m.get("risk"),
                "api_version": m.get("api_version"),
                "path": m.get("path"),
                "business_purpose": m.get("business_purpose"),
                "verification_status": m.get("verification_status"),
                "enabled": m.get("enabled"),
            }
            for m in matches
        ]
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0

    print(f"Found {len(matches)} matching SmartUp operation(s):")
    for m in matches:
        purpose = f" — {m['business_purpose']}" if m.get("business_purpose") else ""
        meta_tag = f"[{m.get('risk')} | {m.get('api_version')} | {m.get('module')}]"
        print(f"- {m['id']} {meta_tag}: {m['path']}{purpose}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
