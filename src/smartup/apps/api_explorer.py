"""Reference Application A: Offline SmartUp API Explorer.

Provides multilingual operation search, risk/generation/module filtering,
contract & ambiguity inspection, and contract-validated synthetic request building
with zero network access.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from smartup.catalog import load_catalog
from smartup.contracts import validate_request_contract
from smartup.discovery import (
    find_related_operations,
    format_operation_contract,
    search_operations,
)
from smartup.models import CatalogDocument
from smartup.sdk.registry import OperationRegistry


class ApiExplorerApp:
    """Credential-free interactive API discovery & contract explorer."""

    def __init__(
        self,
        catalog: CatalogDocument | None = None,
        coverage_by_id: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self.catalog = catalog or load_catalog()
        self.registry = OperationRegistry(self.catalog)
        self._ops = {op.id: op for op in self.catalog.operations}
        self._coverage = coverage_by_id or {}

    @classmethod
    def from_repo(cls, repo_root: Path) -> ApiExplorerApp:
        cat = load_catalog(repo_root / "catalog" / "catalog.json")
        cov_path = repo_root / "catalog" / "coverage_matrix.json"
        cov_map: dict[str, dict[str, Any]] = {}
        if cov_path.exists():
            raw_cov = json.loads(cov_path.read_text(encoding="utf-8"))
            cov_map = {
                str(r["operation_id"]): r
                for r in raw_cov.get("operations", [])
                if isinstance(r, dict) and "operation_id" in r
            }
        return cls(cat, cov_map)

    def search(
        self,
        *,
        query: str | None = None,
        module: str | None = None,
        risk: str | None = None,
        api_version: str | None = None,
        limit: int = 15,
    ) -> list[dict[str, Any]]:
        hits = search_operations(
            self.catalog,
            query=query,
            module=module,
            risk=risk,
            api_version=api_version,
            limit=limit,
        )
        return [
            {
                "id": h.operation.id,
                "score": h.score,
                "module": h.operation.module,
                "risk": h.operation.risk.value,
                "api_version": h.operation.api_version.value,
                "path": h.operation.path,
                "verification_status": h.operation.verification_status.value,
                "enabled": h.operation.enabled,
                "matched_terms": list(h.matched_terms),
            }
            for h in hits
        ]

    def inspect(self, operation_id: str) -> dict[str, Any]:
        cov = self._coverage.get(operation_id)
        detail = format_operation_contract(self.catalog, operation_id, coverage_entry=cov)
        lifecycle = self.registry.get_lifecycle_summary(operation_id)
        detail["contract_hashes"] = {
            "request": lifecycle.request_contract_hash,
            "response": lifecycle.response_contract_hash,
            "operation": lifecycle.operation_contract_hash,
        }
        detail["related_details"] = [
            {
                "id": rel.id,
                "risk": rel.risk.value,
                "api_version": rel.api_version.value,
                "path": rel.path,
            }
            for rel in find_related_operations(self.catalog, operation_id)
        ]
        return detail

    def generate_synthetic_request(self, operation_id: str) -> dict[str, Any]:
        op = self.registry.get(operation_id, allow_unsupported=True)
        if op.verification_status.value == "unsupported":
            raise ValueError(f"Operation '{operation_id}' is unsupported")
        example = op.synthetic_request_example
        errors = validate_request_contract(op, example)
        return {
            "operation_id": op.id,
            "method": op.http_method,
            "path": op.path,
            "headers": {
                **op.required_authentication.headers,
                "Content-Type": "application/json",
            },
            "payload": example,
            "contract_validation_errors": errors,
            "valid": len(errors) == 0,
            "execution_disabled": True,
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SmartUp API Explorer (Offline)")
    parser.add_argument("--query", "-q", type=str)
    parser.add_argument("--inspect", type=str)
    parser.add_argument("--synthetic-request", type=str)
    args = parser.parse_args(argv)

    app = ApiExplorerApp()
    if args.inspect:
        print(json.dumps(app.inspect(args.inspect), indent=2, ensure_ascii=False))
        return 0
    if args.synthetic_request:
        print(
            json.dumps(
                app.generate_synthetic_request(args.synthetic_request), indent=2, ensure_ascii=False
            )
        )
        return 0
    print(json.dumps(app.search(query=args.query), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
