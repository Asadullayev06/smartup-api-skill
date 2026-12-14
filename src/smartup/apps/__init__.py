"""Offline mock-backed reference applications demonstrating safe SmartUp patterns."""

from smartup.apps.api_explorer import ApiExplorerApp
from smartup.apps.postgres_sync import POSTGRES_DDL, PostgresSyncSimulator
from smartup.apps.price_monitor import PriceMonitorApp

__all__ = [
    "ApiExplorerApp",
    "POSTGRES_DDL",
    "PostgresSyncSimulator",
    "PriceMonitorApp",
]
