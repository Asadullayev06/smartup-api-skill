"""SmartUp API Skill core models, catalog validation, security policies, and Phase 0.2 verifier."""

from smartup.auth import (
    AuthConfigurationError,
    AuthMode,
    SmartUpRuntimeConfig,
    inspect_environment,
    load_runtime_config,
)
from smartup.catalog import load_catalog, validate_catalog_data, validate_catalog_file
from smartup.migration import compare_captures, inspect_response_envelope
from smartup.models import (
    ApiVersion,
    CatalogDocument,
    EvidenceSource,
    OperationRisk,
    OperationSpec,
    SourceKind,
    VerificationRecord,
    VerificationStatus,
)
from smartup.read_verifier import (
    EndpointCheckResult,
    VerificationOutcome,
    assert_read_only_eligible,
    build_bounded_read_payload,
    classify_read_response,
    path_project_code,
    resolve_project_code,
    run_read_verification,
)
from smartup.security import (
    DEFAULT_BASE_URL,
    RETIRED_HOSTS,
    SecurityError,
    WriteApprovalToken,
    assert_operation_allowed,
    canonical_payload_hash,
    frame_untrusted_payload,
    redact_secrets,
    sanitize_error_message,
    validate_api_url,
    validate_redirect_target,
)

__version__ = "0.2.0a1"

__all__ = [
    "ApiVersion",
    "AuthConfigurationError",
    "AuthMode",
    "CatalogDocument",
    "DEFAULT_BASE_URL",
    "EndpointCheckResult",
    "EvidenceSource",
    "OperationRisk",
    "OperationSpec",
    "RETIRED_HOSTS",
    "SecurityError",
    "SmartUpRuntimeConfig",
    "SourceKind",
    "VerificationOutcome",
    "VerificationRecord",
    "VerificationStatus",
    "WriteApprovalToken",
    "__version__",
    "assert_operation_allowed",
    "assert_read_only_eligible",
    "build_bounded_read_payload",
    "canonical_payload_hash",
    "classify_read_response",
    "compare_captures",
    "frame_untrusted_payload",
    "inspect_environment",
    "inspect_response_envelope",
    "load_catalog",
    "load_runtime_config",
    "path_project_code",
    "redact_secrets",
    "resolve_project_code",
    "run_read_verification",
    "sanitize_error_message",
    "validate_api_url",
    "validate_catalog_data",
    "validate_catalog_file",
    "validate_redirect_target",
]
