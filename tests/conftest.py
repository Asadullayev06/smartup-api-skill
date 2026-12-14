"""Shared pytest fixtures isolating local incident-lock state from host environment."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolate_incident_state(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("SMARTUP_INCIDENT_STATE_PATH", str(tmp_path / "incident_lock.json"))
