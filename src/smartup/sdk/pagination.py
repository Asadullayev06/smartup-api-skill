"""Shared SmartUp pagination engine across all 5 documented pagination strategies."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import tempfile
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import StrEnum
from pathlib import Path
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
class ContinuationState:
    """Strategy-specific continuation checkpoint bound to operation, filter, contract, & scope."""

    mode: str
    operation_id: str
    filter_hash: str
    contract_hash: str
    scope_digest: str
    sync_generation: int
    cursor: str = "0"
    offset: int = 0
    page_number: int = 1
    window_index: int = 0
    last_cursor: str | None = None
    next_cursor: str | None = None
    partial_page_consumed: bool = False

    def to_json(self) -> str:
        return json.dumps(
            {
                "mode": self.mode,
                "operation_id": self.operation_id,
                "filter_hash": self.filter_hash,
                "contract_hash": self.contract_hash,
                "scope_digest": self.scope_digest,
                "sync_generation": self.sync_generation,
                "cursor": self.cursor,
                "offset": self.offset,
                "page_number": self.page_number,
                "window_index": self.window_index,
                "last_cursor": self.last_cursor,
                "next_cursor": self.next_cursor,
                "partial_page_consumed": self.partial_page_consumed,
            },
            sort_keys=True,
            separators=(",", ":"),
        )

    @classmethod
    def from_json(cls, raw: str) -> ContinuationState:
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise PaginationError("Corrupted continuation checkpoint JSON") from exc
        if not isinstance(data, dict):
            raise PaginationError("Continuation checkpoint must be a JSON object")
        required_keys = (
            "mode",
            "operation_id",
            "filter_hash",
            "contract_hash",
            "scope_digest",
            "sync_generation",
        )
        for k in required_keys:
            if k not in data:
                raise PaginationError(f"Corrupted continuation checkpoint: missing {k!r}")
        try:
            gen = int(data["sync_generation"])
            offset = int(data.get("offset", 0))
            page_number = int(data.get("page_number", 1))
            window_index = int(data.get("window_index", 0))
        except (TypeError, ValueError) as exc:
            raise PaginationError("Corrupted numeric bounds in continuation checkpoint") from exc
        if gen < 1 or offset < 0 or page_number < 1 or window_index < 0:
            raise PaginationError("Out-of-bounds continuation checkpoint position")
        return cls(
            mode=str(data["mode"]),
            operation_id=str(data["operation_id"]),
            filter_hash=str(data["filter_hash"]),
            contract_hash=str(data["contract_hash"]),
            scope_digest=str(data["scope_digest"]),
            sync_generation=gen,
            cursor=str(data.get("cursor", "0")),
            offset=offset,
            page_number=page_number,
            window_index=window_index,
            last_cursor=(str(data["last_cursor"]) if data.get("last_cursor") is not None else None),
            next_cursor=(str(data["next_cursor"]) if data.get("next_cursor") is not None else None),
            partial_page_consumed=bool(data.get("partial_page_consumed", False)),
        )

    def assert_compatible(
        self,
        *,
        operation_id: str,
        mode: str,
        filter_hash: str,
        contract_hash: str,
        scope_digest: str,
        sync_generation: int | None = None,
    ) -> None:
        if self.operation_id != operation_id or self.mode != mode:
            raise PaginationError(
                "Checkpoint continuation incompatible with operation or pagination mode",
                operation_id=operation_id,
            )
        if self.filter_hash and filter_hash and self.filter_hash != filter_hash:
            raise PaginationError(
                "Checkpoint continuation filter_hash mismatch; start new generation",
                operation_id=operation_id,
            )
        if self.contract_hash and contract_hash and self.contract_hash != contract_hash:
            raise PaginationError(
                "Checkpoint continuation contract_hash mismatch; start new generation",
                operation_id=operation_id,
            )
        if self.scope_digest and scope_digest and self.scope_digest != scope_digest:
            raise PaginationError(
                "Checkpoint continuation scope_digest mismatch",
                operation_id=operation_id,
            )
        if sync_generation is not None and self.sync_generation != sync_generation:
            raise PaginationError(
                "Checkpoint continuation sync_generation mismatch",
                operation_id=operation_id,
            )


@dataclass(frozen=True)
class PaginationResult:
    """Structured pagination summary returned on read executions and streams."""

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
    continuation: ContinuationState | None = None


def compute_request_filter_hash(payload: Mapping[str, Any]) -> str:
    """Hash request filters excluding mutable pagination position keys."""
    filtered = {k: v for k, v in payload.items() if k not in ("offset", "page_number")}
    canon = json.dumps(filtered, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()[:24]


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


class BoundedDigestSet:
    """Memory-bounded exact duplicate digest set that spills to private temp SQLite at high N."""

    def __init__(self, *, in_memory_cap: int = 20_000) -> None:
        self.in_memory_cap = max(64, in_memory_cap)
        self._mem: set[int] = set()
        self._spilled = False
        self._db_path: Path | None = None
        self._conn: sqlite3.Connection | None = None

    @staticmethod
    def _digest_int(sig: str) -> int:
        raw = hashlib.blake2b(sig.encode("utf-8"), digest_size=8).digest()
        return int.from_bytes(raw, "big", signed=True)

    def _spill_to_sqlite(self) -> None:
        fd, path_str = tempfile.mkstemp(prefix="smartup_dedup_", suffix=".db")
        import os

        os.close(fd)
        p = Path(path_str)
        conn = sqlite3.connect(p, isolation_level=None)
        conn.execute("PRAGMA journal_mode=OFF")
        conn.execute("PRAGMA synchronous=OFF")
        conn.execute("CREATE TABLE seen (d INTEGER PRIMARY KEY)")
        conn.execute("BEGIN")
        conn.executemany("INSERT OR IGNORE INTO seen(d) VALUES (?)", [(d,) for d in self._mem])
        conn.commit()
        self._mem.clear()
        self._db_path = p
        self._conn = conn
        self._spilled = True

    def check_and_add_batch(self, sigs: list[str]) -> list[str]:
        """Insert signatures in batch and return signatures already seen before."""
        if not sigs:
            return []
        dups: list[str] = []
        if not self._spilled:
            for sig in sigs:
                di = self._digest_int(sig)
                if di in self._mem:
                    dups.append(sig)
                else:
                    self._mem.add(di)
            if len(self._mem) > self.in_memory_cap:
                self._spill_to_sqlite()
            return dups

        assert self._conn is not None
        digests = [(self._digest_int(s), s) for s in sigs]
        self._conn.execute("BEGIN")
        for di, sig in digests:
            cur = self._conn.execute("INSERT OR IGNORE INTO seen(d) VALUES (?)", (di,))
            if cur.rowcount == 0:
                dups.append(sig)
        self._conn.commit()
        return dups

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            finally:
                self._conn = None
        if self._db_path is not None:
            try:
                self._db_path.unlink(missing_ok=True)
            finally:
                self._db_path = None
        self._mem.clear()


@dataclass
class PaginationTracker:
    """Stateful pagination controller handling all 5 modes, continuation state, & budgets."""

    operation: OperationSpec
    base_payload: dict[str, Any]
    max_pages: int = 10
    max_rows: int | None = None
    page_size: int | None = None
    start_cursor: str = "0"
    start_offset: int | None = None
    start_page_number: int | None = None
    start_window_index: int = 0
    filter_hash: str = ""
    contract_hash: str = ""
    scope_digest: str = ""
    sync_generation: int = 1
    continuation: ContinuationState | None = None
    dedup_memory_cap: int = 20_000

    cursor: str = field(init=False)
    offset: int = field(init=False)
    page_number: int = field(init=False)
    window_index: int = field(init=False)
    pages_fetched: int = 0
    rows_returned: int = 0
    last_cursor: str | None = None
    next_cursor: str | None = None
    partial_page_consumed: bool = False
    completed: bool = False
    completeness: PaginationCompleteness = PaginationCompleteness.INCOMPLETE_UNKNOWN
    incomplete_reason: str | None = None
    duplicate_row_keys: list[str] = field(default_factory=list)
    duplicate_pages_detected: int = 0
    _seen_cursors: set[str] = field(default_factory=set, init=False)
    _seen_page_order: deque[str] = field(default_factory=lambda: deque(maxlen=512), init=False)
    _seen_page_digests: set[str] = field(default_factory=set, init=False)
    _dedup_set: BoundedDigestSet = field(init=False)

    def __post_init__(self) -> None:
        if self.max_pages <= 0:
            raise PaginationError("max_pages must be >= 1", operation_id=self.operation.id)
        if self.max_rows is not None and self.max_rows <= 0:
            raise PaginationError("max_rows must be >= 1", operation_id=self.operation.id)

        if not self.filter_hash:
            self.filter_hash = compute_request_filter_hash(self.base_payload)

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

        if self.continuation is not None:
            self.continuation.assert_compatible(
                operation_id=self.operation.id,
                mode=mode,
                filter_hash=self.filter_hash,
                contract_hash=self.contract_hash,
                scope_digest=self.scope_digest,
                sync_generation=self.sync_generation,
            )
            self.cursor = self.continuation.cursor
            self.offset = self.continuation.offset
            self.page_number = self.continuation.page_number
            self.window_index = self.continuation.window_index
        else:
            self.cursor = self.start_cursor
            self.offset = (
                self.start_offset
                if self.start_offset is not None
                else int(self.base_payload.get("offset", 0) or 0)
            )
            self.page_number = (
                self.start_page_number
                if self.start_page_number is not None
                else int(self.base_payload.get("page_number", 1) or 1)
            )
            self.window_index = self.start_window_index

        if self.offset < 0 or self.page_number < 1 or self.window_index < 0:
            raise PaginationError(
                "Negative offset/window or invalid page_number",
                operation_id=self.operation.id,
            )

        self._dedup_set = BoundedDigestSet(in_memory_cap=self.dedup_memory_cap)

    def _remember_page_digest(self, digest: str) -> bool:
        if digest in self._seen_page_digests:
            return True
        if len(self._seen_page_order) == self._seen_page_order.maxlen:
            oldest = self._seen_page_order.popleft()
            self._seen_page_digests.discard(oldest)
        self._seen_page_order.append(digest)
        self._seen_page_digests.add(digest)
        return False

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

    def clip_rows_to_budget(self, rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
        """Truncate incoming rows to remaining max_rows without overrunning budget."""
        if self.max_rows is None:
            return rows, False
        remaining = max(0, self.max_rows - self.rows_returned)
        if len(rows) > remaining:
            return rows[:remaining], True
        return rows, False

    def observe_page(
        self,
        *,
        envelope: Mapping[str, Any],
        rows: list[dict[str, Any]],
        request_body: Mapping[str, Any],
        truncated_by_row_budget: bool = False,
    ) -> bool:
        """Record a fetched page and return True when another page should be fetched."""
        self.pages_fetched += 1
        meta_raw = envelope.get("meta")
        meta_obj = meta_raw if isinstance(meta_raw, Mapping) else None
        page_digest = _canonical_page_digest(rows)

        if rows:
            sigs = [_row_identity_signature(r) for r in rows]
            dups = self._dedup_set.check_and_add_batch(sigs)
            if dups and len(self.duplicate_row_keys) < 50:
                self.duplicate_row_keys.extend(dups[: 50 - len(self.duplicate_row_keys)])
        self.rows_returned += len(rows)

        if truncated_by_row_budget:
            # Never advance cursor/offset/page past unconsumed rows in a clipped page.
            self.partial_page_consumed = True
            self.completed = False
            self.completeness = PaginationCompleteness.INCOMPLETE_BUDGET
            self.incomplete_reason = "max_rows_budget_reached"
            self.next_cursor = self.last_cursor
            return False

        mode = self.operation.pagination.mode
        terminal = False
        if mode == "cursor-headers":
            if meta_raw is not None and not isinstance(meta_raw, Mapping):
                self.completed = False
                self.completeness = PaginationCompleteness.INCOMPLETE_UNKNOWN
                self.incomplete_reason = "malformed_pagination_metadata"
                return False
            if meta_obj is None or "next_cursor" not in meta_obj:
                self.completed = False
                self.completeness = PaginationCompleteness.INCOMPLETE_UNKNOWN
                self.incomplete_reason = "missing_next_cursor_metadata"
                return False
            raw_nc = meta_obj.get("next_cursor")
            if raw_nc is None or isinstance(raw_nc, (bool, dict, list)):
                self.completed = False
                self.completeness = PaginationCompleteness.INCOMPLETE_UNKNOWN
                self.incomplete_reason = "malformed_next_cursor_metadata"
                return False
            next_cur = str(raw_nc).strip()
            self.next_cursor = next_cur
            if next_cur in ("", "-1"):
                terminal = True
            else:
                if next_cur in self._seen_cursors:
                    self.completed = False
                    self.completeness = PaginationCompleteness.INCOMPLETE_CURSOR_CYCLE
                    self.incomplete_reason = "cursor_cycle_detected"
                    return False
                if rows and self._remember_page_digest(page_digest):
                    self.duplicate_pages_detected += 1
                    self.completed = False
                    self.completeness = PaginationCompleteness.INCOMPLETE_DUPLICATE_PAGE
                    self.incomplete_reason = "duplicate_page_detected"
                    return False
                self.cursor = next_cur
        elif mode == "offset-limit":
            lim = int(request_body.get("limit", 10))
            raw_count = envelope.get("count")
            total_count: int | None = None
            if raw_count not in (None, ""):
                try:
                    total_count = int(normalize_decimal(raw_count, field_name="count") or 0)
                except ValueError:
                    self.completed = False
                    self.completeness = PaginationCompleteness.INCOMPLETE_UNKNOWN
                    self.incomplete_reason = "malformed_count_metadata"
                    return False
            if total_count is not None and len(rows) == 0 and self.offset < total_count:
                self.completed = False
                self.completeness = PaginationCompleteness.INCOMPLETE_UNKNOWN
                self.incomplete_reason = "unexpected_empty_page_before_total_count"
                return False
            if (len(rows) < lim and total_count is None) or (
                total_count is not None and self.offset + len(rows) >= total_count
            ):
                terminal = True
            else:
                if rows and self._remember_page_digest(page_digest):
                    self.duplicate_pages_detected += 1
                    self.completed = False
                    self.completeness = PaginationCompleteness.INCOMPLETE_DUPLICATE_PAGE
                    self.incomplete_reason = "duplicate_page_detected"
                    return False
                self.offset += lim
        elif mode == "page-number":
            if len(rows) == 0:
                terminal = True
            else:
                if self._remember_page_digest(page_digest):
                    self.duplicate_pages_detected += 1
                    self.completed = False
                    self.completeness = PaginationCompleteness.INCOMPLETE_DUPLICATE_PAGE
                    self.incomplete_reason = "duplicate_page_detected"
                    return False
                self.page_number += 1
        else:
            terminal = True

        if terminal:
            self.completed = True
            self.completeness = PaginationCompleteness.COMPLETE
            self.incomplete_reason = None
            return False

        if self.max_rows is not None and self.rows_returned >= self.max_rows:
            self.completed = False
            self.completeness = PaginationCompleteness.INCOMPLETE_BUDGET
            self.incomplete_reason = "max_rows_budget_reached"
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

    def continuation_state(self) -> ContinuationState:
        return ContinuationState(
            mode=self.operation.pagination.mode,
            operation_id=self.operation.id,
            filter_hash=self.filter_hash,
            contract_hash=self.contract_hash,
            scope_digest=self.scope_digest,
            sync_generation=self.sync_generation,
            cursor=self.cursor,
            offset=self.offset,
            page_number=self.page_number,
            window_index=self.window_index,
            last_cursor=self.last_cursor,
            next_cursor=self.next_cursor,
            partial_page_consumed=self.partial_page_consumed,
        )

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
            continuation=self.continuation_state(),
        )

    def close(self) -> None:
        self._dedup_set.close()
