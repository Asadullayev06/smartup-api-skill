"""Shared SmartUp pagination engine across all 5 documented pagination strategies."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import StrEnum
from typing import Any

from smartup.models import OperationSpec
from smartup.sdk.errors import PaginationError, RequestValidationError
from smartup.sdk.normalization import normalize_decimal


class PaginationCompleteness(StrEnum):
    """Explicit completion classification distinguishing partial vs complete exports."""

    COMPLETE = "complete"
    INCOMPLETE_BUDGET = "incomplete_budget"
    INCOMPLETE_RATE_LIMIT = "incomplete_rate_limit"
    INCOMPLETE_QUOTA = "incomplete_quota"
    INCOMPLETE_CURSOR_CYCLE = "incomplete_cursor_cycle"
    INCOMPLETE_DUPLICATE_PAGE = "incomplete_duplicate_page"
    INCOMPLETE_UNKNOWN = "incomplete_unknown"


@dataclass(frozen=True)
class PaginationResult:
    """Structured pagination summary returned on read executions."""

    mode: str
    completed: bool
    completeness: PaginationCompleteness
    incomplete_reason: str | None = None
    pages_fetched: int = 0
    rows_returned: int = 0
    last_cursor: str | None = None
    next_cursor: str | None = None
    duplicate_row_keys: tuple[str, ...] = ()
    duplicate_pages_detected: int = 0


def page_size_ceiling_for(operation: OperationSpec) -> int | None:
    """Return documented page-size ceiling for paginated endpoints."""
    mode = operation.pagination.mode
    if mode == "cursor-headers":
        return 1000
    if mode in ("offset-limit", "page-number"):
        return 100
    return None


def iter_date_windows(
    start_date: date,
    end_date: date,
    *,
    window_days: int = 1,
    date_format: str = "%d.%m.%Y %H:%M:%S",
) -> list[tuple[str, str]]:
    """Partition an inclusive date interval into explicit bounded SmartUp windows."""
    if end_date < start_date:
        raise RequestValidationError("end_date cannot precede start_date")
    if window_days <= 0 or window_days > 30:
        raise RequestValidationError("window_days must be between 1 and 30")

    windows: list[tuple[str, str]] = []
    cur = start_date
    while cur <= end_date:
        win_end = min(end_date, cur + timedelta(days=window_days - 1))
        if date_format == "%d.%m.%Y":
            s_val = cur.strftime("%d.%m.%Y")
            e_val = win_end.strftime("%d.%m.%Y")
        elif date_format == "%d/%m/%Y":
            s_val = cur.strftime("%d/%m/%Y")
            e_val = win_end.strftime("%d/%m/%Y")
        elif date_format == "%Y-%m-%dT%H:%M:%S":
            s_val = f"{cur.strftime('%Y-%m-%d')}T00:00:00"
            e_val = f"{win_end.strftime('%Y-%m-%d')}T23:59:59"
        else:
            s_val = f"{cur.strftime('%d.%m.%Y')} 00:00:00"
            e_val = f"{win_end.strftime('%d.%m.%Y')} 23:59:59"
        windows.append((s_val, e_val))
        cur = win_end + timedelta(days=1)
    return windows


def _canonical_page_digest(rows: list[Any]) -> str:
    serialized = json.dumps(
        rows,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _row_identity_signature(row: Mapping[str, Any]) -> str:
    for key_combo in (
        ("filial_id", "deal_id"),
        ("deal_id",),
        ("product_id",),
        ("person_id",),
        ("code",),
        ("external_id",),
        ("id",),
    ):
        if all(row.get(k) not in (None, "") for k in key_combo):
            return "|".join(f"{k}={row[k]}" for k in key_combo)
    return json.dumps(dict(row), sort_keys=True, ensure_ascii=False)


@dataclass
class PaginationTracker:
    """Stateful single-run pagination controller handling cursors, offsets, pages, and cycles."""

    operation: OperationSpec
    base_payload: dict[str, Any]
    max_pages: int = 10
    max_rows: int | None = None
    page_size: int | None = None
    start_cursor: str = "0"

    cursor: str = field(init=False)
    offset: int = field(init=False)
    page_number: int = field(init=False)
    pages_fetched: int = 0
    rows_returned: int = 0
    last_cursor: str | None = None
    next_cursor: str | None = None
    completed: bool = False
    completeness: PaginationCompleteness = PaginationCompleteness.INCOMPLETE_UNKNOWN
    incomplete_reason: str | None = None
    duplicate_row_keys: list[str] = field(default_factory=list)
    duplicate_pages_detected: int = 0
    _seen_cursors: set[str] = field(default_factory=set, init=False)
    _seen_page_digests: set[str] = field(default_factory=set, init=False)
    _seen_row_sigs: set[str] = field(default_factory=set, init=False)

    def __post_init__(self) -> None:
        if self.max_pages <= 0:
            raise PaginationError("max_pages must be >= 1", operation_id=self.operation.id)
        if self.max_rows is not None and self.max_rows <= 0:
            raise PaginationError("max_rows must be >= 1", operation_id=self.operation.id)

        ceiling = page_size_ceiling_for(self.operation)
        mode = self.operation.pagination.mode
        effective_size = self.page_size
        if effective_size is not None:
            if effective_size <= 0:
                raise PaginationError("page_size must be >= 1", operation_id=self.operation.id)
            if ceiling is not None and effective_size > ceiling:
                raise PaginationError(
                    f"page_size {effective_size} exceeds documented ceiling {ceiling}",
                    operation_id=self.operation.id,
                    details={"ceiling": ceiling},
                )
            if mode in ("none", "default-30-day-window"):
                raise PaginationError(
                    f"Endpoint '{self.operation.id}' uses '{mode}' "
                    "and rejects unsupported page_size",
                    operation_id=self.operation.id,
                )

        if "limit" in self.base_payload and self.base_payload["limit"] is not None:
            lim = int(self.base_payload["limit"])
            if lim <= 0 or (ceiling is not None and lim > ceiling):
                raise PaginationError(
                    f"limit={lim} outside valid bounds 1..{ceiling}",
                    operation_id=self.operation.id,
                )

        self.cursor = self.start_cursor
        self.offset = int(self.base_payload.get("offset", 0) or 0)
        self.page_number = int(self.base_payload.get("page_number", 1) or 1)

    def build_page_request(self) -> tuple[dict[str, Any], dict[str, str]]:
        """Construct endpoint-specific body/headers without injecting unsupported keys."""
        mode = self.operation.pagination.mode
        body = dict(self.base_payload)
        headers: dict[str, str] = {}
        ceiling = page_size_ceiling_for(self.operation)

        if mode == "cursor-headers":
            if self.cursor in self._seen_cursors:
                raise PaginationError(
                    f"Cursor cycle detected before request at cursor={self.cursor!r}",
                    operation_id=self.operation.id,
                )
            self._seen_cursors.add(self.cursor)
            headers["cursor"] = self.cursor
            lim = self.page_size if self.page_size is not None else min(100, ceiling or 1000)
            headers["limit"] = str(lim)
            self.last_cursor = self.cursor
        elif mode == "offset-limit":
            lim = (
                self.page_size
                if self.page_size is not None
                else int(body.get("limit", min(50, ceiling or 100)))
            )
            body["offset"] = self.offset
            body["limit"] = lim
        elif mode == "page-number":
            body["page_number"] = self.page_number

        return body, headers

    def observe_page(
        self,
        *,
        envelope: Mapping[str, Any],
        rows: list[dict[str, Any]],
        request_body: Mapping[str, Any],
    ) -> bool:
        """Record a fetched page and return True when another page should be fetched."""
        self.pages_fetched += 1
        meta_obj = envelope.get("meta") if isinstance(envelope.get("meta"), Mapping) else None
        page_digest = _canonical_page_digest(rows)

        for r in rows:
            sig = _row_identity_signature(r)
            if sig in self._seen_row_sigs:
                self.duplicate_row_keys.append(sig)
            else:
                self._seen_row_sigs.add(sig)
        self.rows_returned += len(rows)

        if self.max_rows is not None and self.rows_returned >= self.max_rows:
            self.completed = False
            self.completeness = PaginationCompleteness.INCOMPLETE_BUDGET
            self.incomplete_reason = "max_rows_budget_reached"
            return False

        mode = self.operation.pagination.mode
        if mode == "cursor-headers":
            if meta_obj is None or "next_cursor" not in meta_obj:
                self.completed = False
                self.completeness = PaginationCompleteness.INCOMPLETE_UNKNOWN
                self.incomplete_reason = "missing_next_cursor_metadata"
                return False
            next_cur = str(meta_obj.get("next_cursor") or "")
            self.next_cursor = next_cur
            if next_cur in ("", "-1"):
                self.completed = True
                self.completeness = PaginationCompleteness.COMPLETE
                self.incomplete_reason = None
                return False
            if next_cur in self._seen_cursors:
                self.completed = False
                self.completeness = PaginationCompleteness.INCOMPLETE_CURSOR_CYCLE
                self.incomplete_reason = "cursor_cycle_detected"
                return False
            if page_digest in self._seen_page_digests and rows:
                self.duplicate_pages_detected += 1
                self.completed = False
                self.completeness = PaginationCompleteness.INCOMPLETE_DUPLICATE_PAGE
                self.incomplete_reason = "duplicate_page_detected"
                return False
            self._seen_page_digests.add(page_digest)
            self.cursor = next_cur
        elif mode == "offset-limit":
            lim = int(request_body.get("limit", 10))
            raw_count = envelope.get("count")
            total_count: int | None = None
            if raw_count not in (None, ""):
                try:
                    total_count = int(normalize_decimal(raw_count, field_name="count") or 0)
                except ValueError:
                    total_count = None
            if (len(rows) < lim and total_count is None) or (
                total_count is not None and self.offset + len(rows) >= total_count
            ):
                self.completed = True
                self.completeness = PaginationCompleteness.COMPLETE
                self.incomplete_reason = None
                return False
            if page_digest in self._seen_page_digests and rows:
                self.duplicate_pages_detected += 1
                self.completed = False
                self.completeness = PaginationCompleteness.INCOMPLETE_DUPLICATE_PAGE
                self.incomplete_reason = "duplicate_page_detected"
                return False
            self._seen_page_digests.add(page_digest)
            self.offset += lim
        elif mode == "page-number":
            # Short page on page-number cannot prove completion unless rows is empty.
            if len(rows) == 0:
                self.completed = True
                self.completeness = PaginationCompleteness.COMPLETE
                self.incomplete_reason = None
                return False
            if page_digest in self._seen_page_digests and rows:
                self.duplicate_pages_detected += 1
                self.completed = False
                self.completeness = PaginationCompleteness.INCOMPLETE_DUPLICATE_PAGE
                self.incomplete_reason = "duplicate_page_detected"
                return False
            self._seen_page_digests.add(page_digest)
            self.page_number += 1
        else:
            # Unpaginated or 1-window bounded read finishes in one response.
            self.completed = True
            self.completeness = PaginationCompleteness.COMPLETE
            self.incomplete_reason = None
            return False

        if self.pages_fetched >= self.max_pages:
            self.completed = False
            self.completeness = PaginationCompleteness.INCOMPLETE_BUDGET
            self.incomplete_reason = "max_pages_budget_reached"
            return False
        return True

    def mark_halted(
        self,
        *,
        completeness: PaginationCompleteness,
        reason: str,
    ) -> None:
        self.completed = False
        self.completeness = completeness
        self.incomplete_reason = reason

    def build_result(self) -> PaginationResult:
        return PaginationResult(
            mode=self.operation.pagination.mode,
            completed=self.completed,
            completeness=self.completeness,
            incomplete_reason=self.incomplete_reason,
            pages_fetched=self.pages_fetched,
            rows_returned=self.rows_returned,
            last_cursor=self.last_cursor,
            next_cursor=self.next_cursor,
            duplicate_row_keys=tuple(self.duplicate_row_keys[:50]),
            duplicate_pages_detected=self.duplicate_pages_detected,
        )
