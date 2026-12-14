"""Standalone credential-free offline SmartUp API search & inspection CLI.

Works using Python 3.12+ standard library only so standalone skill installs
can discover endpoints, parameters, quirks, and safety rules without repo deps.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

_TOKEN_RE = re.compile(r"[0-9A-Za-zА-Яа-яЁёЎўҚқҒғҲҳ'_]+")


def _default_catalog_path() -> Path:
    script_dir = Path(__file__).resolve().parent
    skill_dir = script_dir.parent
    repo_root = skill_dir.parent.parent
    candidates = [
        repo_root / "catalog" / "catalog.json",
        skill_dir / "assets" / "operation_index.json",
        skill_dir / "assets" / "catalog.json",
    ]
    for cand in candidates:
        if cand.exists():
            return cand
    return skill_dir / "assets" / "catalog.json"


def _default_index_path() -> Path | None:
    cand = Path(__file__).resolve().parent.parent / "assets" / "operation_index.json"
    return cand if cand.exists() else None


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


def _load_records(
    catalog_path: Path, index_path: Path | None
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    data = json.loads(catalog_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("operations"), list):
        raise ValueError(f"Invalid catalog file: {catalog_path}")

    index_by_id: dict[str, dict[str, Any]] = {}
    synonyms: dict[str, list[str]] = {}
    if index_path and index_path.exists():
        idx_data = json.loads(index_path.read_text(encoding="utf-8"))
        synonyms = idx_data.get("multilingual_synonyms", {})
        for row in idx_data.get("operations", []):
            if isinstance(row, dict) and "id" in row:
                index_by_id[str(row["id"])] = row
    elif "multilingual_synonyms" in data:
        synonyms = data.get("multilingual_synonyms", {})

    return {"data": data, "synonyms": synonyms}, index_by_id


def _merge_record(op: dict[str, Any], idx_row: dict[str, Any] | None) -> dict[str, Any]:
    merged = dict(idx_row or {})
    merged.update(op)
    return merged


def _expand_concepts(query: str, synonyms: dict[str, list[str]]) -> tuple[list[str], set[str]]:
    tokens = _tokenize(query)
    concepts: set[str] = set()
    for tok in tokens:
        for concept, aliases in synonyms.items():
            if (
                tok == concept
                or any(tok == a.lower().replace("'", "") for a in aliases)
                or len(tok) >= 4
                and any(
                    a.lower().replace("'", "").startswith(tok)
                    or tok.startswith(a.lower().replace("'", ""))
                    for a in aliases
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

        blob_parts = [
            str(rec.get("id", "")),
            str(rec.get("title", "")),
            str(rec.get("module", "")),
            str(rec.get("official_group", "")),
            str(rec.get("business_purpose", "")),
            str(rec.get("path", "")),
            " ".join(rec.get("required_parameters", []) or []),
            " ".join(rec.get("optional_parameters", []) or []),
            " ".join(rec.get("concepts", []) or []),
        ]
        blob = " ".join(blob_parts).lower()
        blob_tokens = set(_tokenize(blob))
        score = 0
        op_id = str(rec.get("id", "")).lower()
        op_path = str(rec.get("path", "")).lower()

        if q_lower == op_id:
            score += 100
        elif q_lower in op_id:
            score += 45
        if q_lower in op_path:
            score += 35

        for tok in q_tokens:
            if tok in op_id:
                score += 20
            elif tok in blob_tokens:
                score += 12
            elif tok in blob:
                score += 8

        rec_concepts = set(rec.get("concepts", []) or [])
        for concept in q_concepts:
            if concept in rec_concepts:
                score += 18
            elif any(a.lower() in blob_tokens for a in synonyms.get(concept, [])):
                score += 14

        if score > 0:
            scored.append((score, rec))

    scored.sort(
        key=lambda item: (-item[0], 0 if item[1].get("risk") == "read" else 1, item[1]["id"])
    )
    return [rec for _, rec in scored[:limit]]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Search and inspect documented SmartUp API operations completely offline."
    )
    parser.add_argument(
        "--catalog", type=Path, default=_default_catalog_path(), help="Catalog JSON path"
    )
    parser.add_argument("--query", "-q", type=str, help="Search keywords (EN/RU/UZ)")
    parser.add_argument("--module", "-m", type=str, help="Filter by module (e.g. sales, warehouse)")
    parser.add_argument("--risk", "-r", choices=["read", "write", "destructive", "unknown"])
    parser.add_argument(
        "--api-version",
        choices=["classic", "v2-list", "v2-export", "v3", "unknown"],
    )
    parser.add_argument(
        "--show", type=str, help="Display full documented contract for one operation ID"
    )
    parser.add_argument("--related", type=str, help="List related operations for one operation ID")
    parser.add_argument("--include-unsupported", action="store_true")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--json", action="store_true", help="Output JSON")
    args = parser.parse_args(argv)

    idx_path = _default_index_path()
    loaded, index_by_id = _load_records(args.catalog, idx_path)
    raw_ops = loaded["data"]["operations"]
    records = [_merge_record(op, index_by_id.get(str(op.get("id")))) for op in raw_ops]
    by_id = {str(r["id"]): r for r in records}

    if args.show:
        rec = by_id.get(args.show)
        if rec is None:
            print(f"Operation not found: {args.show}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(rec, indent=2, ensure_ascii=False))
            return 0
        print(
            f"{rec['id']} [{rec.get('risk')} | "
            f"{rec.get('api_version')} | enabled={rec.get('enabled')}]"
        )
        print(f"Method/Path: {rec.get('http_method') or rec.get('method')} {rec['path']}")
        print(f"Module/Group: {rec.get('module')} / {rec.get('official_group', 'n/a')}")
        if rec.get("business_purpose"):
            print(f"Purpose: {rec['business_purpose']}")
        req_auth = rec.get("required_authentication", {})
        headers = rec.get("required_headers") or req_auth.get("headers") or {}
        print(f"Headers: {headers}")
        print(f"Required params: {rec.get('required_parameters', [])}")
        print(f"Optional params: {rec.get('optional_parameters', [])[:15]}")
        pag = rec.get("pagination") or {"mode": rec.get("pagination_mode")}
        print(f"Pagination: {pag}")
        print(f"Date formats: {rec.get('date_time_formats')}")
        print(
            f"Status: {rec.get('verification_status')} | "
            f"Origin badge: {rec.get('official_origin_badge')}"
        )
        print(f"Limitations: {rec.get('limitations')}")
        if rec.get("related_operations"):
            print(f"Related: {rec['related_operations']}")
        return 0

    if args.related:
        rec = by_id.get(args.related)
        if rec is None:
            print(f"Operation not found: {args.related}", file=sys.stderr)
            return 2
        rel_ids = rec.get("related_operations") or []
        if not rel_ids:
            rel_ids = [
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
        loaded["synonyms"],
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
