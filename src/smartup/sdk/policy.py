"""Execution policy, organization isolation, and fail-closed incident guards."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from smartup.auth import (
    LiveAuthorizationBoundary,
    LiveVerificationAuthorization,
    SharedIncidentStateStore,
)
from smartup.catalog import ALPHA_RUNTIME_ACTIVATION_ENABLED, compute_operation_contract_hash
from smartup.models import OperationRisk, OperationSpec, VerificationStatus
from smartup.read_verifier import (
    OrgScopeConfidence,
    OrgScopeModel,
    OrgScopeSuspensionError,
    assert_no_org_scope_suspension,
    classify_org_scope_model,
    record_org_scope_incident,
)
from smartup.sdk.config import ExecutionMode, OrganizationContext, SmartUpConfig
from smartup.sdk.errors import (
    IncidentSuspensionError,
    OperationUnavailableError,
    OrganizationScopeError,
    WriteExecutionDisabledError,
)
from smartup.security import DEFAULT_BASE_URL, PreparedWriteApproval, prepare_write_approval


@dataclass(frozen=True)
class OrgScopeCheckOutcome:
    """Result of evaluating per-row organization ownership against OrganizationContext."""

    model: OrgScopeModel
    confidence: OrgScopeConfidence
    observed_filial_ids: tuple[str, ...]
    observed_filial_codes: tuple[str, ...]
    row_count: int
    confirmed_row_count: int = 0
    unconfirmed_row_count: int = 0
    unknown_row_count: int = 0
    conflicting_row_count: int = 0


_CONFIDENCE_RANK: dict[OrgScopeConfidence, int] = {
    OrgScopeConfidence.ORG_MISMATCH: 0,
    OrgScopeConfidence.MULTI_ORG_LEAK_DETECTED: 1,
    OrgScopeConfidence.HEADER_ONLY_UNVERIFIED: 2,
    OrgScopeConfidence.CONSISTENT_SINGLE_ORG_UNCONFIRMED_ID: 3,
    OrgScopeConfidence.CONFIRMED_SINGLE_ORG: 4,
    OrgScopeConfidence.UNKNOWN: 5,
}


def aggregate_org_scope_outcomes(
    operation: OperationSpec,
    outcomes: Sequence[OrgScopeCheckOutcome],
) -> OrgScopeCheckOutcome:
    """Conservatively combine per-page ownership outcomes without promoting unverified pages."""
    scope_model = classify_org_scope_model(operation)
    non_empty = [o for o in outcomes if o.row_count > 0]
    if not non_empty:
        return OrgScopeCheckOutcome(
            model=scope_model,
            confidence=OrgScopeConfidence.UNKNOWN,
            observed_filial_ids=(),
            observed_filial_codes=(),
            row_count=0,
        )
    worst = min(non_empty, key=lambda o: _CONFIDENCE_RANK.get(o.confidence, 2)).confidence
    all_ids = tuple(sorted({fid for o in non_empty for fid in o.observed_filial_ids}))
    all_codes = tuple(sorted({fc for o in non_empty for fc in o.observed_filial_codes}))
    return OrgScopeCheckOutcome(
        model=scope_model,
        confidence=worst,
        observed_filial_ids=all_ids,
        observed_filial_codes=all_codes,
        row_count=sum(o.row_count for o in non_empty),
        confirmed_row_count=sum(o.confirmed_row_count for o in non_empty),
        unconfirmed_row_count=sum(o.unconfirmed_row_count for o in non_empty),
        unknown_row_count=sum(o.unknown_row_count for o in non_empty),
        conflicting_row_count=sum(o.conflicting_row_count for o in non_empty),
    )


class ExecutionPolicyEngine:
    """Enforces Phase 2 offline/mock boundaries, org isolation, and write disablement."""

    def __init__(
        self,
        config: SmartUpConfig,
        *,
        shared_incident_store: SharedIncidentStateStore | None = None,
        incident_state_path: Path | None = None,
        live_auth_boundary: LiveAuthorizationBoundary | None = None,
        live_authorization: LiveVerificationAuthorization | None = None,
    ) -> None:
        self.config = config
        self.shared_incident_store = shared_incident_store
        self.incident_state_path = incident_state_path
        self.live_auth_boundary = live_auth_boundary
        self.live_authorization = live_authorization

    def assert_read_execution_allowed(
        self,
        operation: OperationSpec,
        *,
        has_mock_transport: bool,
    ) -> None:
        """Fail closed unless operation is an eligible read and mock/live policy permits it."""
        if (
            not operation.official_verified
            or operation.verification_status == VerificationStatus.UNSUPPORTED
        ):
            raise OperationUnavailableError(
                f"Operation '{operation.id}' is undocumented or unsupported",
                operation_id=operation.id,
            )
        if operation.risk != OperationRisk.READ:
            raise WriteExecutionDisabledError(
                f"Operation '{operation.id}' is risk={operation.risk.value}; "
                "mutations cannot run through read execution and write execution is disabled",
                operation_id=operation.id,
            )

        if self.shared_incident_store is not None:
            try:
                self.shared_incident_store.assert_not_suspended()
            except OrgScopeSuspensionError as exc:
                raise IncidentSuspensionError(
                    str(exc),
                    operation_id=operation.id,
                ) from exc

        is_mock = (
            self.config.execution_mode in (ExecutionMode.MOCK, ExecutionMode.FIXTURE)
            and not self.config.allow_live_network
        )
        if is_mock:
            if not has_mock_transport:
                raise OperationUnavailableError(
                    "Refusing to construct a live network transport when no mock transport "
                    "was provided",
                    operation_id=operation.id,
                )
            if self.config.proxy_url is not None:
                raise OperationUnavailableError(
                    "Proxy configuration is forbidden in offline mock/fixture execution mode",
                    operation_id=operation.id,
                )
            prov = self.config.credential_provider
            if prov is not None and prov.is_live_credential:
                raise OperationUnavailableError(
                    "Mock execution mode refuses live CredentialProvider secrets",
                    operation_id=operation.id,
                )
            return

        # Live network execution remains strictly disabled in Phase 2 (and F21/F32/F36 active).
        try:
            assert_no_org_scope_suspension(self.incident_state_path)
        except OrgScopeSuspensionError as exc:
            raise IncidentSuspensionError(str(exc), operation_id=operation.id) from exc

        if not ALPHA_RUNTIME_ACTIVATION_ENABLED or not operation.enabled:
            raise OperationUnavailableError(
                f"Live execution for '{operation.id}' is disabled in v0.5.0-alpha "
                "(incident suspension and activation controls active)",
                operation_id=operation.id,
            )

        if self.live_auth_boundary is None or self.live_authorization is None:
            raise IncidentSuspensionError(
                "Trusted LiveAuthorizationBoundary and signed authorization required",
                operation_id=operation.id,
            )

    def assert_write_execution_blocked(self, operation: OperationSpec) -> None:
        """Fail closed for every write/destructive operation in Phase 2."""
        raise WriteExecutionDisabledError(
            f"Write execution is disabled in Phase 2 for '{operation.id}' "
            f"(risk={operation.risk.value}); use prepare_write() for local validation only",
            operation_id=operation.id,
        )

    def build_local_write_approval_preview(
        self,
        operation: OperationSpec,
        *,
        payload: dict[str, Any] | list[Any],
        actor: str,
        project_code: str,
        now: datetime | None = None,
    ) -> PreparedWriteApproval:
        """Create an unsigned PreparedWriteApproval bound to org, origin, contract, and payload."""
        if operation.risk not in (OperationRisk.WRITE, OperationRisk.DESTRUCTIVE):
            raise OperationUnavailableError(
                f"prepare_write expects write/destructive risk, got {operation.risk.value}",
                operation_id=operation.id,
            )
        org = self.config.organization
        f_code = org.filial_code or org.filial_id
        canon_payload: dict[str, Any] = (
            payload if isinstance(payload, dict) else {"_array_payload": payload}
        )
        env_val = (
            "sandbox" if self.config.environment == "offline-mock" else self.config.environment
        )
        return prepare_write_approval(
            operation,
            payload=canon_payload,
            tenant=org.tenant_id,
            filial_id=org.filial_id,
            filial_code=f_code,
            environment=env_val,
            actor=actor,
            api_origin=DEFAULT_BASE_URL,
            project_code=project_code,
            now=now,
        )

    def evaluate_response_org_scope(
        self,
        operation: OperationSpec,
        rows: Sequence[Mapping[str, Any]],
        *,
        org: OrganizationContext | None = None,
        record_incident_on_mismatch: bool = False,
    ) -> OrgScopeCheckOutcome:
        """Verify organization ownership per record without equating filial_id and filial_code."""
        ctx = org or self.config.organization
        scope_model = classify_org_scope_model(operation)
        if not rows:
            return OrgScopeCheckOutcome(
                model=scope_model,
                confidence=OrgScopeConfidence.UNKNOWN,
                observed_filial_ids=(),
                observed_filial_codes=(),
                row_count=0,
            )

        code_map = ctx.filial_codes_by_id()
        authorized_codes = set(code_map.values())
        seen_ids: set[str] = set()
        seen_codes: set[str] = set()
        confirmed = 0
        unconfirmed = 0
        unknown = 0
        conflicting = 0

        for row in rows:
            raw_fid = row.get("filial_id")
            raw_fcode = row.get("filial_code")
            fid = str(raw_fid).strip() if raw_fid is not None and str(raw_fid).strip() else None
            fcode = (
                str(raw_fcode).strip()
                if raw_fcode is not None and str(raw_fcode).strip()
                else None
            )
            if fid is not None:
                seen_ids.add(fid)
            if fcode is not None:
                seen_codes.add(fcode)

            # 1. Explicit filial_id authorization checks
            if fid is not None:
                if fid not in ctx.allowed_filial_ids:
                    self._maybe_record_mismatch(
                        operation.id,
                        operation.path,
                        OrgScopeConfidence.ORG_MISMATCH,
                        record_incident_on_mismatch,
                    )
                    raise OrganizationScopeError(
                        "Response row contains filial_id outside authorized OrganizationContext",
                        operation_id=operation.id,
                    )
                if ctx.strict_single_branch and fid != ctx.filial_id:
                    self._maybe_record_mismatch(
                        operation.id,
                        operation.path,
                        OrgScopeConfidence.MULTI_ORG_LEAK_DETECTED
                        if len(seen_ids) > 1
                        else OrgScopeConfidence.ORG_MISMATCH,
                        record_incident_on_mismatch,
                    )
                    raise OrganizationScopeError(
                        "Strict single-branch isolation violated by returned row filial_id",
                        operation_id=operation.id,
                    )

            # 2. Explicit filial_code & cross-identifier consistency checks
            if fcode is not None:
                if fid is not None:
                    expected_code = ctx.expected_code_for(fid)
                    if expected_code is not None and fcode != expected_code:
                        conflicting += 1
                        self._maybe_record_mismatch(
                            operation.id,
                            operation.path,
                            OrgScopeConfidence.ORG_MISMATCH,
                            record_incident_on_mismatch,
                        )
                        raise OrganizationScopeError(
                            "Contradictory row filial_id and filial_code ownership evidence",
                            operation_id=operation.id,
                        )
                    if ctx.strict_single_branch and ctx.filial_code and fcode != ctx.filial_code:
                        conflicting += 1
                        self._maybe_record_mismatch(
                            operation.id,
                            operation.path,
                            OrgScopeConfidence.ORG_MISMATCH,
                            record_incident_on_mismatch,
                        )
                        raise OrganizationScopeError(
                            "Returned row filial_code mismatches configured filial_code",
                            operation_id=operation.id,
                        )
                    if authorized_codes and expected_code is None and fcode not in authorized_codes:
                        conflicting += 1
                        self._maybe_record_mismatch(
                            operation.id,
                            operation.path,
                            OrgScopeConfidence.ORG_MISMATCH,
                            record_incident_on_mismatch,
                        )
                        raise OrganizationScopeError(
                            "Unknown filial_code encountered alongside filial_id",
                            operation_id=operation.id,
                        )
                elif authorized_codes:
                    # Only filial_code is present; check explicit configured code bindings.
                    mapped_fid = ctx.filial_id_for_code(fcode)
                    if mapped_fid is None or mapped_fid not in ctx.allowed_filial_ids:
                        self._maybe_record_mismatch(
                            operation.id,
                            operation.path,
                            OrgScopeConfidence.ORG_MISMATCH,
                            record_incident_on_mismatch,
                        )
                        raise OrganizationScopeError(
                            "Returned row filial_code is outside authorized branch code bindings",
                            operation_id=operation.id,
                        )
                    if ctx.strict_single_branch and mapped_fid != ctx.filial_id:
                        self._maybe_record_mismatch(
                            operation.id,
                            operation.path,
                            OrgScopeConfidence.ORG_MISMATCH,
                            record_incident_on_mismatch,
                        )
                        raise OrganizationScopeError(
                            "Strict single-branch violation via mapped filial_code",
                            operation_id=operation.id,
                        )

            # 3. Classify individual row ownership certainty
            if fid is not None:
                if fcode is not None and not authorized_codes and ctx.filial_code is None:
                    # filial_id confirmed, unverified filial_code also present
                    confirmed += 1
                else:
                    confirmed += 1
            elif fcode is not None:
                if authorized_codes and ctx.filial_id_for_code(fcode) is not None:
                    confirmed += 1
                else:
                    # Never equate filial_code with filial_id implicitly
                    unconfirmed += 1
            else:
                unknown += 1

        if (
            ctx.strict_single_branch
            and not ctx.filial_codes_by_id()
            and len(seen_codes) > 1
        ):
            self._maybe_record_mismatch(
                operation.id,
                operation.path,
                OrgScopeConfidence.MULTI_ORG_LEAK_DETECTED,
                record_incident_on_mismatch,
            )
            raise OrganizationScopeError(
                "Multiple filial_code values returned under strict single-branch policy",
                operation_id=operation.id,
            )

        total = len(rows)
        if scope_model == OrgScopeModel.COMPANY_GLOBAL_REFERENCE and unknown == total:
            confidence = OrgScopeConfidence.HEADER_ONLY_UNVERIFIED
        elif confirmed == total:
            confidence = OrgScopeConfidence.CONFIRMED_SINGLE_ORG
        elif unknown == 0 and conflicting == 0 and unconfirmed > 0:
            confidence = OrgScopeConfidence.CONSISTENT_SINGLE_ORG_UNCONFIRMED_ID
        else:
            # Mixed confirmed + missing ownership OR all missing -> NEVER promote to confirmed!
            confidence = OrgScopeConfidence.HEADER_ONLY_UNVERIFIED

        return OrgScopeCheckOutcome(
            model=scope_model,
            confidence=confidence,
            observed_filial_ids=tuple(sorted(seen_ids)),
            observed_filial_codes=tuple(sorted(seen_codes)),
            row_count=total,
            confirmed_row_count=confirmed,
            unconfirmed_row_count=unconfirmed,
            unknown_row_count=unknown,
            conflicting_row_count=conflicting,
        )

    def _maybe_record_mismatch(
        self,
        operation_id: str,
        path: str,
        confidence: OrgScopeConfidence,
        enabled: bool,
    ) -> None:
        if not enabled:
            return
        record_org_scope_incident(
            operation_id=operation_id,
            path=path,
            classification=confidence.value,
            auth_transport_mode=self.config.execution_mode.value,
            notes=f"SDK runtime detected {confidence.value} on {operation_id}",
            incident_state_path=self.incident_state_path,
            shared_incident_store=self.shared_incident_store,
        )


def compute_operation_hash(operation: OperationSpec) -> str:
    """Re-export deterministic operation hash helper for SDK policy checks."""
    return compute_operation_contract_hash(operation)
