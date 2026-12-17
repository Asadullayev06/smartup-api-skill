"""Shared quota, budget, and rate-limit state management for sync and async SDK clients."""

from __future__ import annotations

import asyncio
import threading
import time
import weakref
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from smartup.sdk.errors import QuotaExceededError, UnknownQuotaStateError
from smartup.sdk.normalization import normalize_decimal


class QuotaStatus(StrEnum):
    """Explicit classification of SmartUp API quota and rate-limit state."""

    KNOWN_AVAILABLE = "known_available"
    KNOWN_EXHAUSTED = "known_exhausted"
    UNLIMITED = "unlimited"
    UNKNOWN = "unknown"
    RATE_LIMITED = "rate_limited"


@dataclass(frozen=True)
class QuotaState:
    """Parsed SmartUp `limits` object and Retry-After metadata without manufactured numbers."""

    status: QuotaStatus
    has_limit: str | None = None
    left_limit_quant: Decimal | None = None
    limit_quant: Decimal | None = None
    request_quant: Decimal | None = None
    day_range_limit: Decimal | None = None
    object_count: Decimal | None = None
    retry_after_seconds: float | None = None
    observed_at_utc: datetime = field(default_factory=lambda: datetime.now(UTC))

    def to_sanitized_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "has_limit": self.has_limit,
            "left_limit_quant": (
                format(self.left_limit_quant, "f")
                if self.left_limit_quant is not None
                else None
            ),
            "limit_quant": (
                format(self.limit_quant, "f") if self.limit_quant is not None else None
            ),
            "retry_after_seconds": self.retry_after_seconds,
        }


def parse_retry_after(headers: Mapping[str, str] | None) -> float | None:
    """Parse numeric Retry-After header seconds if present."""
    if not headers:
        return None
    for k, v in headers.items():
        if k.lower() == "retry-after":
            try:
                sec = float(str(v).strip())
                return sec if sec >= 0.0 else None
            except ValueError:
                return None
    return None


def parse_quota_state(
    payload: Mapping[str, Any] | None,
    *,
    http_status: int = 200,
    headers: Mapping[str, str] | None = None,
    quota_floor: int = 0,
) -> QuotaState:
    """Parse SmartUp quota state strictly without inventing values on missing metadata."""
    retry_after = parse_retry_after(headers)
    limits = payload.get("limits") if isinstance(payload, Mapping) else None
    if http_status == 429:
        parsed_left: Decimal | None = None
        has_lim: str | None = None
        if isinstance(limits, Mapping):
            raw_hl = limits.get("has_limit")
            has_lim = str(raw_hl).strip().upper() if raw_hl not in (None, "") else None
            raw_left = limits.get("left_limit_quant")
            if raw_left not in (None, ""):
                try:
                    parsed_left = normalize_decimal(raw_left, field_name="left_limit_quant")
                except ValueError:
                    parsed_left = None
        return QuotaState(
            status=QuotaStatus.RATE_LIMITED,
            has_limit=has_lim,
            left_limit_quant=parsed_left,
            retry_after_seconds=retry_after,
        )

    if not isinstance(limits, Mapping):
        return QuotaState(status=QuotaStatus.UNKNOWN, retry_after_seconds=retry_after)

    raw_flag = limits.get("has_limit")
    has_limit = str(raw_flag).strip().upper() if raw_flag not in (None, "") else None
    if has_limit == "N":
        return QuotaState(
            status=QuotaStatus.UNLIMITED,
            has_limit="N",
            retry_after_seconds=retry_after,
        )

    if has_limit != "Y":
        return QuotaState(
            status=QuotaStatus.UNKNOWN,
            has_limit=has_limit,
            retry_after_seconds=retry_after,
        )

    def _opt_dec(name: str) -> Decimal | None:
        raw = limits.get(name)
        if raw in (None, ""):
            return None
        try:
            return normalize_decimal(raw, field_name=name)
        except ValueError:
            return None

    left = _opt_dec("left_limit_quant")
    if left is None:
        return QuotaState(
            status=QuotaStatus.UNKNOWN,
            has_limit="Y",
            limit_quant=_opt_dec("limit_quant"),
            request_quant=_opt_dec("request_quant"),
            day_range_limit=_opt_dec("day_range_limit"),
            object_count=_opt_dec("object_count"),
            retry_after_seconds=retry_after,
        )

    status = QuotaStatus.KNOWN_EXHAUSTED if left <= quota_floor else QuotaStatus.KNOWN_AVAILABLE
    return QuotaState(
        status=status,
        has_limit="Y",
        left_limit_quant=left,
        limit_quant=_opt_dec("limit_quant"),
        request_quant=_opt_dec("request_quant"),
        day_range_limit=_opt_dec("day_range_limit"),
        object_count=_opt_dec("object_count"),
        retry_after_seconds=retry_after,
    )


class QuotaManager:
    """Thread-safe and asyncio-aware shared quota and request budget coordinator."""

    def __init__(
        self,
        *,
        max_requests: int = 100,
        quota_floor: int = 0,
        require_known_quota: bool = False,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if max_requests <= 0:
            raise ValueError("max_requests must be >= 1")
        if quota_floor < 0:
            raise ValueError("quota_floor must be >= 0")
        self.max_requests = max_requests
        self.quota_floor = quota_floor
        self.require_known_quota = require_known_quota
        self.clock: Callable[[], float] = clock or time.monotonic
        self._sync_lock = threading.Lock()
        self._async_locks: weakref.WeakKeyDictionary[
            asyncio.AbstractEventLoop, asyncio.Lock
        ] = weakref.WeakKeyDictionary()
        self._requests_used = 0
        self._blocked_until: float = 0.0
        self._last_state: QuotaState = QuotaState(status=QuotaStatus.UNKNOWN)

    @property
    def requests_used(self) -> int:
        with self._sync_lock:
            return self._requests_used

    @property
    def requests_remaining(self) -> int:
        with self._sync_lock:
            return max(0, self.max_requests - self._requests_used)

    @property
    def last_state(self) -> QuotaState:
        with self._sync_lock:
            return self._last_state

    def _acquire_locked(self, operation_id: str) -> None:
        now = self.clock()
        if now < self._blocked_until:
            wait_sec = round(self._blocked_until - now, 3)
            raise QuotaExceededError(
                f"Client is temporarily rate-limited ({wait_sec}s remaining)",
                operation_id=operation_id,
                http_status=429,
                error_classification="rate_limited",
                retryable=True,
                details={"retry_after_seconds": wait_sec},
            )
        if self._requests_used >= self.max_requests:
            raise QuotaExceededError(
                f"Configured max_requests budget ({self.max_requests}) exhausted",
                operation_id=operation_id,
                error_classification="request_budget_exhausted",
                retryable=False,
                details={"max_requests": self.max_requests},
            )
        if self._last_state.status == QuotaStatus.KNOWN_EXHAUSTED:
            raise QuotaExceededError(
                f"SmartUp quota floor ({self.quota_floor}) reached",
                operation_id=operation_id,
                error_classification="quota_floor_reached",
                retryable=False,
            )
        self._requests_used += 1

    def acquire_sync(self, operation_id: str) -> None:
        """Reserve one request slot under synchronous lock protection."""
        with self._sync_lock:
            self._acquire_locked(operation_id)

    async def acquire_async(self, operation_id: str) -> None:
        """Reserve one request slot under per-loop asyncio + thread-safe lock coordination."""
        loop = asyncio.get_running_loop()
        with self._sync_lock:
            lock = self._async_locks.get(loop)
            if lock is None:
                lock = asyncio.Lock()
                self._async_locks[loop] = lock
        async with lock:
            with self._sync_lock:
                self._acquire_locked(operation_id)

    def observe_response(
        self,
        operation_id: str,
        *,
        payload: Mapping[str, Any] | None,
        http_status: int,
        headers: Mapping[str, str] | None = None,
        expects_limits_object: bool = False,
    ) -> QuotaState:
        """Update shared quota state from response metadata and check policy floors."""
        state = parse_quota_state(
            payload,
            http_status=http_status,
            headers=headers,
            quota_floor=self.quota_floor,
        )
        with self._sync_lock:
            self._last_state = state
            if state.status == QuotaStatus.RATE_LIMITED:
                cooldown = (
                    state.retry_after_seconds if state.retry_after_seconds is not None else 1.0
                )
                self._blocked_until = max(self._blocked_until, self.clock() + cooldown)

        if state.status == QuotaStatus.RATE_LIMITED:
            raise QuotaExceededError(
                "SmartUp API returned HTTP 429 rate limit",
                operation_id=operation_id,
                http_status=429,
                error_classification="rate_limited",
                retryable=True,
                details={"retry_after_seconds": state.retry_after_seconds},
            )
        if (
            self.require_known_quota
            and (expects_limits_object or state.has_limit == "Y")
            and http_status == 200
            and state.status == QuotaStatus.UNKNOWN
        ):
            raise UnknownQuotaStateError(
                "Endpoint expects limits metadata or set has_limit='Y' "
                "with unknown remaining quota",
                operation_id=operation_id,
                http_status=http_status,
            )
        return state
