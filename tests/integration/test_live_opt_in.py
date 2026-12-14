"""Opt-in live read / sandbox integration skeleton.

Skipped by default in offline runs. Never performs production writes.
"""

from __future__ import annotations

import os

import pytest

LIVE_ENABLED = os.getenv("SMARTUP_LIVE_TESTS") == "1" and bool(os.getenv("SMARTUP_USERNAME"))


@pytest.mark.integration
@pytest.mark.skipif(
    not LIVE_ENABLED,
    reason="Opt-in live credentials unavailable (Phase 0.1 offline)",
)
def test_opt_in_live_read_placeholder() -> None:
    pytest.skip("Live read transport is scheduled for Phase 2/0.2 after migration verification")
