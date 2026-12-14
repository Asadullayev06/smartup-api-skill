"""Pydantic data models for the SmartUp API catalog and verification lifecycle."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class OperationRisk(StrEnum):
    """Business-effect risk classification independent of HTTP verb."""

    READ = "read"
    WRITE = "write"
    DESTRUCTIVE = "destructive"
    UNKNOWN = "unknown"


class ApiVersion(StrEnum):
    """SmartUp API endpoint generation."""

    CLASSIC = "classic"
    V2_LIST = "v2-list"
    V2_EXPORT = "v2-export"
    V3 = "v3"
    UNKNOWN = "unknown"


class VerificationStatus(StrEnum):
    """Six-stage verification lifecycle plus deprecated/unsupported states."""

    DISCOVERED = "discovered"
    OFFICIALLY_DOCUMENTED = "officially_documented"
    MOCK_TESTED = "mock-tested"
    LIVE_READ_TESTED = "live_read_tested"
    SANDBOX_WRITE_TESTED = "sandbox_write_tested"
    PRODUCTION_OBSERVED = "production-observed"
    DEPRECATED = "deprecated"
    UNSUPPORTED = "unsupported"


class SourceKind(StrEnum):
    """Distinguishes official vendor sources from third-party implementations."""

    OFFICIAL_DOCUMENTATION = "official-documentation"
    OFFICIAL_ANNOUNCEMENT = "official-announcement"
    THIRD_PARTY_IMPLEMENTATION = "third-party-implementation"
    LIVE_READ_TEST = "live-read-test"
    SANDBOX_WRITE_TEST = "sandbox-write-test"
    PRODUCTION_OBSERVATION = "production-observation"


class EvidenceSource(BaseModel):
    """Provenance record for an endpoint's documentation or observation."""

    model_config = ConfigDict(extra="forbid")

    source_kind: SourceKind
    url: str = Field(min_length=1)
    version_or_date: str = Field(min_length=1)
    origin_badge: str | None = None
    notes: str | None = None


class VerificationRecord(BaseModel):
    """Runtime verification evidence stored separately from verification_status."""

    model_config = ConfigDict(extra="forbid")

    kind: str = Field(
        pattern=r"^(mock-test|live-read-test|sandbox-write-test|production-observed)$"
    )
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    environment: str = Field(pattern=r"^(offline-mock|sandbox|production)$")
    actor: str = Field(min_length=1)
    outcome: str = Field(pattern=r"^(passed|failed|partial|inconclusive|blocked|skipped)$")
    summary: str = Field(min_length=1)
    fixture_hash: str | None = None
    contract_hash: str | None = None
    evidence_hash: str | None = None
    base_url: str | None = None
    operation_id: str | None = None
    api_origin: str | None = None
    http_method: str | None = None
    path: str | None = None
    api_generation: str | None = None
    request_contract_hash: str | None = None
    response_contract_hash: str | None = None
    source_doc_revision: str | None = None
    test_run_id: str | None = None
    timestamp: str | None = None
    auth_outcome: str | None = None
    org_scope_confidence: str | None = None
    sample_coverage: str | None = None
    pagination_confidence: str | None = None
    result_classification: str | None = None
    sanitized_artifact_digest: str | None = None
    authenticity_status: str | None = None
    review_status: str | None = None
    reviewed_by: str | None = None
    reviewed_at: str | None = None
    approval_issuer: str | None = None
    approval_signature: str | None = None


class WireTypeSpec(BaseModel):
    """Endpoint-specific wire serialization metadata (F24)."""

    model_config = ConfigDict(extra="forbid")

    documented_type: str = Field(min_length=1)
    observed_wire_type: str | None = None
    supported_wire_variants: list[str] = Field(default_factory=list)
    normalized_business_type: str = Field(min_length=1)
    precision: str | None = None
    evidence_source: str = Field(min_length=1)


class FieldSummary(BaseModel):
    """Hierarchical schema summary with source provenance and wire semantics (F07/F23-F25)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    type: str = Field(min_length=1)
    required: str = Field(pattern=r"^(required|optional|conditional|unknown)$")
    nullable: bool | None = None
    presence: str | None = Field(
        default=None, pattern=r"^(required|optional|conditional|unknown)$"
    )
    empty_string_accepted: bool | str | None = None
    missing_field_behavior: str | None = None
    provenance: str | None = None
    verification_confidence: str | None = None
    ignored_by_server: bool | None = None
    wire_spec: WireTypeSpec | None = None
    enum: list[str] | None = None
    format: str | None = None
    precision: str | None = None
    constraints: str | None = None
    children: list[FieldSummary] | None = None
    items: FieldSummary | None = None
    notes: str | None = None


class AuthRequirement(BaseModel):
    """Authentication and required routing headers."""

    model_config = ConfigDict(extra="forbid")

    scheme: str = Field(min_length=1)
    headers: dict[str, str]
    external_access_flag_required: bool | str | None = None


class RequestSchemaSummary(BaseModel):
    """Machine-readable request structure summary."""

    model_config = ConfigDict(extra="forbid")

    root_keys: list[str]
    fields: list[FieldSummary]
    notes: str | None = None
    unknown_semantics_notes: list[str] | None = None


class ResponseSchemaSummary(BaseModel):
    """Machine-readable response envelope summary."""

    model_config = ConfigDict(extra="forbid")

    envelope_keys: list[str]
    primary_collection_key: str | None = None
    has_limits_object: bool | None = None
    fields: list[FieldSummary]
    notes: str | None = None
    unknown_semantics_notes: list[str] | None = None


class PaginationSummary(BaseModel):
    """Pagination semantics for an operation."""

    model_config = ConfigDict(extra="forbid")

    mode: str = Field(
        pattern=r"^(none|default-30-day-window|cursor-headers|offset-limit|page-number|unknown)$"
    )
    details: str | None = None


class OperationSpec(BaseModel):
    """Complete catalog record for a SmartUp API operation."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    title: str = Field(min_length=1)
    module: str = Field(min_length=1)
    official_group: str = Field(min_length=1)
    business_purpose: str = Field(min_length=1)
    path: str = Field(pattern=r"^/[A-Za-z0-9_.$:/-]+$")
    http_method: str = Field(pattern=r"^(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)$")
    api_version: ApiVersion
    risk: OperationRisk
    required_authentication: AuthRequirement
    required_permissions: str | None = None
    request_schema: RequestSchemaSummary
    response_schema: ResponseSchemaSummary
    required_parameters: list[str]
    optional_parameters: list[str]
    filtering_and_sorting: str | None = None
    pagination: PaginationSummary
    rate_limits: str | None = None
    error_codes: str | None = None
    application_errors: str | None = None
    date_time_formats: str | None = None
    currency_and_precision: str | None = None
    organizational_scope: str | None = None
    side_effects: str | None = None
    idempotency_behavior: str | None = None
    retry_safety: str | None = None
    reversibility_and_cancellation: str | None = None
    synthetic_request_example: dict[str, Any] | list[Any] | None = None
    synthetic_response_example: dict[str, Any] | None = None
    evidence_sources: list[EvidenceSource] = Field(min_length=1)
    verification_evidence: list[VerificationRecord]
    last_verification_date: str | None = None
    verification_status: VerificationStatus
    official_verified: bool
    live_verified: bool
    approval_required: bool
    sandbox_verified: bool
    readback_verified: bool
    enabled: bool
    limitations: str = Field(min_length=1)
    official_origin_badge: str | None = None


class CatalogDocument(BaseModel):
    """Top-level SmartUp API catalog container."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = 2
    catalog_version: str = Field(min_length=1)
    base_url: str = Field(min_length=1)
    retired_hosts: list[str]
    official_docs_release: str | None = None
    inventory_complete: bool
    inventory_notes: str = Field(min_length=1)
    operations: list[OperationSpec] = Field(min_length=1)
