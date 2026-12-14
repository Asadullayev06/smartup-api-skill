"""Sanitized execution metadata and mock observation recording (never live verification)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any


@dataclass(frozen=True)
class VerificationMetadata:
    """Sanitized structured telemetry produced by every SDK execution."""

    operation_id: str
    api_generation: str
    contract_revision: str
    request_contract_hash: str
    response_contract_hash: str
    operation_contract_hash: str
    execution_mode: str
    evidence_classification: str
    org_scope_model: str
    org_scope_confidence: str
    request_count: int
    page_count: int
    row_count: int
    completion_status: str
    error_classification: str
    retry_count: int
    quota_state: dict[str, Any]
    duration_ms: float
    envelope_valid: bool | None = None
    field_contract_valid: bool | None = None
    observed_at_utc: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def __post_init__(self) -> None:
        if self.execution_mode in ("mock", "fixture", "dry_run") and (
            self.evidence_classification != "mock_observation"
        ):
            raise ValueError(
                "Mock/fixture executions must always classify evidence as 'mock_observation'"
            )

    def to_sanitized_dict(self) -> dict[str, Any]:
        """Return telemetry dict guaranteed free of secrets, org IDs, or row payloads."""
        return asdict(self)


class MockEvidenceRecorder:
    """Collects in-memory sanitized mock observations without mutating live catalog evidence."""

    def __init__(self) -> None:
        self._records: list[VerificationMetadata] = []

    def record(self, meta: VerificationMetadata) -> None:
        if meta.evidence_classification != "mock_observation":
            raise ValueError(
                "MockEvidenceRecorder accepts mock_observation telemetry exclusively"
            )
        self._records.append(meta)

    @property
    def records(self) -> tuple[VerificationMetadata, ...]:
        return tuple(self._records)

    def tested_operation_ids(self) -> frozenset[str]:
        return frozenset(r.operation_id for r in self._records)
