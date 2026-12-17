"""Shared synchronous and asynchronous transport engines over httpx."""

from __future__ import annotations

import asyncio
import json
import ssl
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import httpx

from smartup.catalog import ALPHA_RUNTIME_ACTIVATION_ENABLED
from smartup.models import OperationRisk
from smartup.sdk.config import ExecutionMode, SmartUpConfig, validate_sdk_base_url
from smartup.sdk.errors import (
    OperationUnavailableError,
    RedirectRejectedError,
    RequestTimeoutError,
    TransportError,
)

if TYPE_CHECKING:
    from smartup.sdk.quota import QuotaManager


class DeterministicFaultTransport(httpx.BaseTransport):
    """Explicit opt-in offline base transport for deterministic fault-injection testing."""

    _smartup_offline_fault_transport = True


class AsyncDeterministicFaultTransport(httpx.AsyncBaseTransport):
    """Explicit opt-in async offline base transport for fault-injection testing."""

    _smartup_offline_fault_transport = True


_DISALLOWED_NETWORK_TRANSPORTS: tuple[type[Any], ...] = (
    httpx.HTTPTransport,
    httpx.AsyncHTTPTransport,
    httpx.WSGITransport,
    httpx.ASGITransport,
)


def validate_offline_transport(transport: Any, *, async_mode: bool) -> None:
    """Fail closed unless transport is a verified offline mock or fault-injection interface."""
    if transport is None:
        prefix = "Live async" if async_mode else "Live"
        raise OperationUnavailableError(
            f"{prefix} network transport is disabled in Phase 2; "
            "supply an explicit httpx.MockTransport"
        )
    if isinstance(transport, _DISALLOWED_NETWORK_TRANSPORTS):
        raise OperationUnavailableError(
            f"Real or network-capable transport '{type(transport).__name__}' "
            "is forbidden in offline execution mode"
        )
    if isinstance(transport, httpx.MockTransport):
        return
    expected_base = AsyncDeterministicFaultTransport if async_mode else DeterministicFaultTransport
    if isinstance(transport, expected_base) and getattr(
        transport, "_smartup_offline_fault_transport", False
    ):
        return
    raise OperationUnavailableError(
        f"Untrusted transport '{type(transport).__name__}' rejected; supply httpx.MockTransport "
        f"or {expected_base.__name__}"
    )


@dataclass(frozen=True)
class TransportResponse:
    """Raw HTTP response wrapper enforcing bounded size before JSON parsing."""

    status_code: int
    headers: dict[str, str]
    body_bytes: bytes
    elapsed_ms: float

    def json_object(self, *, operation_id: str) -> Any:
        try:
            return json.loads(self.body_bytes.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise TransportError(
                f"Malformed JSON payload returned for '{operation_id}'",
                operation_id=operation_id,
                http_status=self.status_code,
                error_classification="non_json_response",
                retryable=False,
            ) from exc


def _is_retryable_status(status_code: int) -> bool:
    return status_code in (502, 503, 504)


def _is_operation_retry_safe(risk: OperationRisk, retry_safety_note: str | None) -> bool:
    if risk != OperationRisk.READ:
        return False
    note = (retry_safety_note or "").lower()
    return not ("not retry" in note or "non-idempotent" in note)


def _map_httpx_exception(exc: Exception, *, operation_id: str) -> TransportError:
    if isinstance(exc, httpx.TimeoutException):
        return RequestTimeoutError(
            f"HTTP request timed out ({type(exc).__name__})",
            operation_id=operation_id,
            retryable=True,
        )
    if isinstance(exc, httpx.TooManyRedirects):
        return RedirectRejectedError(
            "Redirect rejected to protect credentials",
            operation_id=operation_id,
            retryable=False,
        )
    cause = exc.__cause__
    if isinstance(cause, ssl.SSLError) or "ssl" in str(exc).lower() or "tls" in str(exc).lower():
        return TransportError(
            f"TLS verification or handshake failed ({type(exc).__name__})",
            operation_id=operation_id,
            error_classification="tls_error",
            retryable=False,
        )
    if "dns" in str(exc).lower() or "name or service not known" in str(exc).lower():
        return TransportError(
            f"DNS resolution failure ({type(exc).__name__})",
            operation_id=operation_id,
            error_classification="dns_error",
            retryable=True,
        )
    return TransportError(
        f"Transport communication failure ({type(exc).__name__})",
        operation_id=operation_id,
        error_classification="transport_error",
        retryable=True,
    )


def _check_response_constraints(
    response: httpx.Response,
    *,
    operation_id: str,
    max_response_bytes: int,
    elapsed_ms: float,
) -> TransportResponse:
    if 300 <= response.status_code < 400:
        raise RedirectRejectedError(
            f"HTTP {response.status_code} redirect rejected; credentials never follow redirects",
            operation_id=operation_id,
            http_status=response.status_code,
            retryable=False,
        )
    raw = response.content
    if len(raw) > max_response_bytes:
        raise TransportError(
            f"Response size {len(raw)} exceeds max_response_bytes={max_response_bytes}",
            operation_id=operation_id,
            http_status=response.status_code,
            error_classification="response_too_large",
            retryable=False,
        )
    headers = {str(k).lower(): str(v) for k, v in response.headers.items()}
    return TransportResponse(
        status_code=response.status_code,
        headers=headers,
        body_bytes=raw,
        elapsed_ms=elapsed_ms,
    )


def _assert_transport_config_safe(config: SmartUpConfig) -> None:
    if (
        config.allow_live_network or config.execution_mode == ExecutionMode.LIVE_DISABLED
    ) and not ALPHA_RUNTIME_ACTIVATION_ENABLED:
        raise OperationUnavailableError(
            "Live network execution is disabled in v0.5.0-alpha; "
            "refusing live transport construction"
        )
    if config.proxy_url is not None:
        raise OperationUnavailableError(
            "Proxy configuration is forbidden in offline mock/fixture execution mode"
        )
    prov = config.credential_provider
    if prov is not None and prov.is_live_credential and not config.allow_live_network:
        raise OperationUnavailableError(
            "Mock execution mode refuses live CredentialProvider secrets"
        )


class SyncTransportEngine:
    """Synchronous transport engine enforcing mock boundary, no redirects, and safe retries."""

    def __init__(
        self,
        config: SmartUpConfig,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self.config = config
        self._sleep = sleep_fn or time.sleep
        is_mock = (
            config.execution_mode in (ExecutionMode.MOCK, ExecutionMode.FIXTURE)
            and not config.allow_live_network
        )
        validate_sdk_base_url(config.base_url, allow_mock_origin=is_mock)
        _assert_transport_config_safe(config)
        validate_offline_transport(transport, async_mode=False)

        self._client = httpx.Client(
            base_url=config.base_url,
            transport=transport,
            verify=True,
            follow_redirects=False,
            timeout=config.timeout_seconds,
            trust_env=False,
        )

    def send(
        self,
        *,
        operation_id: str,
        method: str,
        path: str,
        headers: Mapping[str, str],
        json_body: Any,
        risk: OperationRisk,
        retry_safety_note: str | None = None,
        quota_manager: QuotaManager | None = None,
    ) -> tuple[TransportResponse, int]:
        if risk != OperationRisk.READ:
            raise OperationUnavailableError(
                f"Transport refuses non-read operation '{operation_id}' in Phase 2",
                operation_id=operation_id,
            )
        encoded = json.dumps(json_body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        if len(encoded) > self.config.max_response_bytes:
            raise TransportError(
                "Serialized request exceeds allowed payload bound",
                operation_id=operation_id,
                error_classification="request_too_large",
                retryable=False,
            )

        retry_allowed = _is_operation_retry_safe(risk, retry_safety_note)
        attempts = 1 + (self.config.max_retries if retry_allowed else 0)
        retries_used = 0
        last_exc: TransportError | None = None

        for attempt in range(attempts):
            if quota_manager is not None:
                quota_manager.acquire_sync(operation_id)
            started = time.monotonic()
            try:
                resp = self._client.request(
                    method,
                    path,
                    headers=dict(headers),
                    content=encoded,
                )
                elapsed_ms = round((time.monotonic() - started) * 1000.0, 3)
                wrapped = _check_response_constraints(
                    resp,
                    operation_id=operation_id,
                    max_response_bytes=self.config.max_response_bytes,
                    elapsed_ms=elapsed_ms,
                )
                if (
                    retry_allowed
                    and _is_retryable_status(wrapped.status_code)
                    and attempt < attempts - 1
                ):
                    retries_used += 1
                    self._sleep(min(0.05 * (attempt + 1), 0.5))
                    continue
                return wrapped, retries_used
            except RedirectRejectedError:
                raise
            except TransportError as exc:
                last_exc = exc
                if retry_allowed and exc.retryable and attempt < attempts - 1:
                    retries_used += 1
                    self._sleep(min(0.05 * (attempt + 1), 0.5))
                    continue
                raise
            except httpx.HTTPError as exc:
                mapped = _map_httpx_exception(exc, operation_id=operation_id)
                last_exc = mapped
                if retry_allowed and mapped.retryable and attempt < attempts - 1:
                    retries_used += 1
                    self._sleep(min(0.05 * (attempt + 1), 0.5))
                    continue
                raise mapped from exc

        assert last_exc is not None
        raise last_exc

    def close(self) -> None:
        self._client.close()


class AsyncTransportEngine:
    """Asynchronous transport engine providing parity with SyncTransportEngine."""

    def __init__(
        self,
        config: SmartUpConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        async_sleep_fn: Callable[[float], Any] | None = None,
    ) -> None:
        self.config = config
        self._sleep = async_sleep_fn or asyncio.sleep
        is_mock = (
            config.execution_mode in (ExecutionMode.MOCK, ExecutionMode.FIXTURE)
            and not config.allow_live_network
        )
        validate_sdk_base_url(config.base_url, allow_mock_origin=is_mock)
        _assert_transport_config_safe(config)
        validate_offline_transport(transport, async_mode=True)

        self._client = httpx.AsyncClient(
            base_url=config.base_url,
            transport=transport,
            verify=True,
            follow_redirects=False,
            timeout=config.timeout_seconds,
            trust_env=False,
        )

    async def send(
        self,
        *,
        operation_id: str,
        method: str,
        path: str,
        headers: Mapping[str, str],
        json_body: Any,
        risk: OperationRisk,
        retry_safety_note: str | None = None,
        quota_manager: QuotaManager | None = None,
    ) -> tuple[TransportResponse, int]:
        if risk != OperationRisk.READ:
            raise OperationUnavailableError(
                f"Async transport refuses non-read operation '{operation_id}' in Phase 2",
                operation_id=operation_id,
            )
        encoded = json.dumps(json_body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        if len(encoded) > self.config.max_response_bytes:
            raise TransportError(
                "Serialized request exceeds allowed payload bound",
                operation_id=operation_id,
                error_classification="request_too_large",
                retryable=False,
            )

        retry_allowed = _is_operation_retry_safe(risk, retry_safety_note)
        attempts = 1 + (self.config.max_retries if retry_allowed else 0)
        retries_used = 0
        last_exc: TransportError | None = None

        for attempt in range(attempts):
            if quota_manager is not None:
                await quota_manager.acquire_async(operation_id)
            started = time.monotonic()
            try:
                resp = await self._client.request(
                    method,
                    path,
                    headers=dict(headers),
                    content=encoded,
                )
                elapsed_ms = round((time.monotonic() - started) * 1000.0, 3)
                wrapped = _check_response_constraints(
                    resp,
                    operation_id=operation_id,
                    max_response_bytes=self.config.max_response_bytes,
                    elapsed_ms=elapsed_ms,
                )
                if (
                    retry_allowed
                    and _is_retryable_status(wrapped.status_code)
                    and attempt < attempts - 1
                ):
                    retries_used += 1
                    await self._sleep(min(0.05 * (attempt + 1), 0.5))
                    continue
                return wrapped, retries_used
            except asyncio.CancelledError:
                raise
            except RedirectRejectedError:
                raise
            except TransportError as exc:
                last_exc = exc
                if retry_allowed and exc.retryable and attempt < attempts - 1:
                    retries_used += 1
                    await self._sleep(min(0.05 * (attempt + 1), 0.5))
                    continue
                raise
            except httpx.HTTPError as exc:
                mapped = _map_httpx_exception(exc, operation_id=operation_id)
                last_exc = mapped
                if retry_allowed and mapped.retryable and attempt < attempts - 1:
                    retries_used += 1
                    await self._sleep(min(0.05 * (attempt + 1), 0.5))
                    continue
                raise mapped from exc

        assert last_exc is not None
        raise last_exc

    async def aclose(self) -> None:
        await self._client.aclose()
