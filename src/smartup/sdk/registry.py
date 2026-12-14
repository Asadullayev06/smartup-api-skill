"""Canonical catalog-backed OperationRegistry separating lifecycle stages."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from smartup.catalog import (
    ALPHA_RUNTIME_ACTIVATION_ENABLED,
    compute_operation_contract_hash,
    load_catalog,
)
from smartup.evidence import compute_schema_component_hash
from smartup.models import (
    ApiVersion,
    CatalogDocument,
    OperationRisk,
    OperationSpec,
    VerificationStatus,
)
from smartup.read_verifier import OrgScopeModel, classify_org_scope_model, resolve_project_code
from smartup.sdk.errors import OperationUnavailableError


@dataclass(frozen=True)
class OperationLifecycleSummary:
    """Explicit separation between documentation, modeling, mock runs, and live authorization."""

    operation_id: str
    documented: bool
    modeled: bool
    mock_tested: bool
    live_observed: bool
    fully_verified: bool
    authorized_executable: bool
    verification_status: str
    org_scope_model: str
    pagination_mode: str
    project_code: str
    request_contract_hash: str
    response_contract_hash: str
    operation_contract_hash: str
    limitations: str


class OperationRegistry:
    """Authoritative catalog-backed registry for all 97 documented SmartUp operations."""

    def __init__(self, catalog: CatalogDocument) -> None:
        self.catalog = catalog
        self._by_id: dict[str, OperationSpec] = {op.id: op for op in catalog.operations}
        self._by_path: dict[str, OperationSpec] = {op.path: op for op in catalog.operations}
        self._hash_cache: dict[str, tuple[str, str, str]] = {}
        self._mock_tested_ids: set[str] = set()

    @classmethod
    def from_default(cls) -> OperationRegistry:
        """Load canonical packaged catalog without duplicating JSON sources."""
        return cls(load_catalog())

    @classmethod
    def from_path(cls, catalog_path: Path) -> OperationRegistry:
        """Load and validate an explicit canonical catalog JSON path."""
        return cls(load_catalog(catalog_path))

    def mark_mock_tested(self, operation_id: str) -> None:
        """Record an in-session mock test without modifying canonical live/enabled flags."""
        self._mock_tested_ids.add(operation_id)

    def get(self, operation_id: str, *, allow_unsupported: bool = False) -> OperationSpec:
        """Resolve an operation by ID, rejecting unknown and unsupported operations."""
        op = self._by_id.get(operation_id)
        if op is None:
            raise OperationUnavailableError(
                f"Unknown SmartUp operation: {operation_id!r}",
                operation_id=operation_id,
                error_classification="unknown_operation",
            )
        if (
            not allow_unsupported
            and op.verification_status == VerificationStatus.UNSUPPORTED
        ):
            raise OperationUnavailableError(
                f"Operation '{operation_id}' is marked unsupported and blocked",
                operation_id=operation_id,
                error_classification="unsupported_operation",
            )
        return op

    def get_by_path(self, path: str, *, allow_unsupported: bool = False) -> OperationSpec:
        """Resolve an operation by exact canonical route path."""
        normalized = path if path.startswith("/") else f"/{path}"
        op = self._by_path.get(normalized)
        if op is None:
            raise OperationUnavailableError(
                f"Unknown SmartUp API path: {path!r}",
                error_classification="unknown_operation_path",
            )
        return self.get(op.id, allow_unsupported=allow_unsupported)

    def list_modules(self) -> tuple[str, ...]:
        """List sorted documented module names."""
        return tuple(
            sorted(
                {
                    op.module
                    for op in self.catalog.operations
                    if op.verification_status != VerificationStatus.UNSUPPORTED
                }
            )
        )

    def list_operations(
        self,
        *,
        module: str | None = None,
        risk: OperationRisk | str | None = None,
        api_version: ApiVersion | str | None = None,
        include_unsupported: bool = False,
    ) -> list[OperationSpec]:
        """Filter operations by module, semantic risk, or API generation."""
        risk_val = risk.value if isinstance(risk, OperationRisk) else risk
        ver_val = api_version.value if isinstance(api_version, ApiVersion) else api_version
        out: list[OperationSpec] = []
        for op in self.catalog.operations:
            if (
                not include_unsupported
                and op.verification_status == VerificationStatus.UNSUPPORTED
            ):
                continue
            if module is not None and op.module != module:
                continue
            if risk_val is not None and op.risk.value != risk_val:
                continue
            if ver_val is not None and op.api_version.value != ver_val:
                continue
            out.append(op)
        return out

    def contract_hashes(self, operation_id: str) -> tuple[str, str, str]:
        """Return cached (request_hash, response_hash, operation_hash)."""
        if operation_id not in self._hash_cache:
            op = self.get(operation_id, allow_unsupported=True)
            self._hash_cache[operation_id] = (
                compute_schema_component_hash(op.request_schema),
                compute_schema_component_hash(op.response_schema),
                compute_operation_contract_hash(op),
            )
        return self._hash_cache[operation_id]

    def org_scope_model(self, operation_id: str) -> OrgScopeModel:
        op = self.get(operation_id, allow_unsupported=True)
        return classify_org_scope_model(op)

    def required_headers(self, operation_id: str, *, filial_id: str) -> dict[str, str]:
        op = self.get(operation_id)
        project_code = resolve_project_code(op)
        return {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "project_code": project_code,
            "filial_id": filial_id,
        }

    def get_lifecycle_summary(self, operation_id: str) -> OperationLifecycleSummary:
        op = self.get(operation_id, allow_unsupported=True)
        req_h, resp_h, op_h = self.contract_hashes(operation_id)
        live_observed = op.live_verified or any(
            rec.kind in ("live-read-test", "sandbox-write-test", "production-observed")
            and rec.outcome == "passed"
            for rec in op.verification_evidence
        )
        fully_verified = bool(
            op.official_verified
            and op.live_verified
            and op.verification_status
            in (
                VerificationStatus.LIVE_READ_TESTED,
                VerificationStatus.SANDBOX_WRITE_TESTED,
                VerificationStatus.PRODUCTION_OBSERVED,
            )
            and any(rec.review_status == "approved_by_reviewer" for rec in op.verification_evidence)
        )
        return OperationLifecycleSummary(
            operation_id=op.id,
            documented=op.official_verified,
            modeled=op.official_verified,
            mock_tested=(op.id in self._mock_tested_ids),
            live_observed=live_observed,
            fully_verified=fully_verified,
            authorized_executable=bool(op.enabled and ALPHA_RUNTIME_ACTIVATION_ENABLED),
            verification_status=op.verification_status.value,
            org_scope_model=classify_org_scope_model(op).value,
            pagination_mode=op.pagination.mode,
            project_code=resolve_project_code(op),
            request_contract_hash=req_h,
            response_contract_hash=resp_h,
            operation_contract_hash=op_h,
            limitations=op.limitations,
        )

    def summarize_all(self) -> dict[str, Any]:
        docs = [op for op in self.catalog.operations if op.official_verified]
        return {
            "total_catalog_entries": len(self.catalog.operations),
            "documented_operations": len(docs),
            "read_operations": sum(op.risk == OperationRisk.READ for op in docs),
            "write_operations": sum(op.risk == OperationRisk.WRITE for op in docs),
            "destructive_operations": sum(op.risk == OperationRisk.DESTRUCTIVE for op in docs),
            "unsupported_candidates": len(self.catalog.operations) - len(docs),
            "authorized_executable": sum(
                1
                for op in docs
                if op.enabled and ALPHA_RUNTIME_ACTIVATION_ENABLED
            ),
        }
