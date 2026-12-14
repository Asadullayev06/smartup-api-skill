"""Offline structural and governance validator for SmartUp API catalogs.

Works standalone with Python 3.12+ stdlib for portable Agent Skills packages.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

HOST = "https://app-api.smartup.online"
RISKS = {"read", "write", "destructive", "unknown"}
LIFECYCLE_STATUSES = {
    "discovered",
    "officially_documented",
    "mock-tested",
    "live_read_tested",
    "sandbox_write_tested",
    "production-observed",
    "deprecated",
    "unsupported",
}
LIVE_STATUSES = {"live_read_tested", "sandbox_write_tested", "production-observed"}
RETIRED_HOST_NAMES = {"api.smartup.online", "smartup.online"}


def _validate_path(path: Any) -> bool:
    if not isinstance(path, str):
        return False
    if not re.fullmatch(r"/[A-Za-z0-9_.$:/-]+", path):
        return False
    if "//" in path:
        return False
    return not any(seg in (".", "..") for seg in path.split("/"))


def validate(data: Any) -> list[str]:
    """Validate compact skill catalog (schema_version=2) or canonical catalog."""
    if not isinstance(data, dict):
        return ["catalog must be a JSON object"]
    errors: list[str] = []
    if data.get("schema_version") != 2:
        errors.append("invalid schema_version (expected 2)")
    base_url = data.get("base_url")
    if base_url != HOST:
        errors.append(f"unexpected API host '{base_url}'; expected '{HOST}'")
    elif urlsplit(base_url).hostname in RETIRED_HOST_NAMES:
        errors.append("retired host cannot be base_url")
    if type(data.get("inventory_complete")) is not bool:
        errors.append("inventory_complete must be boolean")

    ops = data.get("operations")
    if not isinstance(ops, list) or not ops:
        return errors + ["operations must be a non-empty list"]

    seen_ids: set[str] = set()
    seen_routes: set[tuple[str, str]] = set()
    for idx, op in enumerate(ops):
        prefix = f"operation {idx}: "
        if not isinstance(op, dict):
            errors.append(prefix + "must be an object")
            continue

        ident = op.get("id")
        if not isinstance(ident, str) or not re.fullmatch(r"[a-z][a-z0-9_-]*", ident):
            errors.append(prefix + "invalid operation id")
        elif ident in seen_ids:
            errors.append(prefix + f"duplicate operation id '{ident}'")
        else:
            seen_ids.add(ident)

        method = op.get("method") or op.get("http_method")
        if method not in ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"):
            errors.append(prefix + "invalid HTTP method")

        path = op.get("path")
        if not _validate_path(path):
            errors.append(prefix + "invalid relative path")
        elif isinstance(method, str):
            route = (method, str(path))
            if route in seen_routes:
                errors.append(prefix + f"duplicate method/path route {route}")
            seen_routes.add(route)

        risk = op.get("risk")
        status = op.get("verification_status")
        if risk not in RISKS:
            errors.append(prefix + "invalid risk")
        if status not in LIFECYCLE_STATUSES:
            errors.append(prefix + "invalid verification_status")

        for flag in (
            "official_verified",
            "live_verified",
            "approval_required",
            "sandbox_verified",
            "readback_verified",
            "enabled",
        ):
            if type(op.get(flag)) is not bool:
                errors.append(prefix + f"{flag} must be boolean")

        if op.get("enabled") is True:
            if risk == "unknown":
                errors.append(prefix + "unknown risk cannot be enabled")
            if status not in LIVE_STATUSES:
                errors.append(prefix + "live/sandbox verification_status required to enable")
            if op.get("official_verified") is not True or op.get("live_verified") is not True:
                errors.append(prefix + "official_verified and live_verified must both be true")
            ev_list = op.get("verification_evidence")
            if isinstance(ev_list, list):
                live_kinds = ("live-read-test", "sandbox-write-test", "production-observed")
                has_live = any(
                    isinstance(r, dict)
                    and r.get("kind") in live_kinds
                    and r.get("outcome") == "passed"
                    for r in ev_list
                )
                if not has_live:
                    errors.append(prefix + "passing live/sandbox verification_evidence required")
            if risk in ("write", "destructive"):
                for key in ("approval_required", "sandbox_verified", "readback_verified"):
                    if op.get(key) is not True:
                        errors.append(prefix + f"write/destructive requires {key}=true")

    return errors


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: validate_catalog.py CATALOG.json")
        return 2
    try:
        data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
        errors = validate(data)
    except (OSError, ValueError) as exc:
        print(f"Invalid catalog: {exc}")
        return 2
    if errors:
        print("\n".join(errors))
        return 1
    print(
        f"Structural validation passed; {len(data['operations'])} operations; "
        f"inventory_complete={data['inventory_complete']}. No live verification performed."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
