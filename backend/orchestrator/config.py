"""Configuration for the Trading Control Plane Orchestrator."""

from __future__ import annotations

import os
from pathlib import Path

from backend.config import BASE_DIR, BOT_CONFIGS, HUB_API_TOKEN

CONTROL_PLANE_DB_PATH = Path(
    os.getenv("CONTROL_PLANE_DB_PATH", str(BASE_DIR / "data" / "control_plane.db"))
)
ORCHESTRATOR_POLL_INTERVAL_SEC = float(os.getenv("ORCHESTRATOR_POLL_INTERVAL_SEC", "2.0"))
MAX_DAILY_DD_USD = float(os.getenv("MAX_DAILY_DD_USD", "150.0"))
MAX_ENGINE_DD_USD = float(os.getenv("MAX_ENGINE_DD_USD", "75.0"))
EMERGENCY_CLOSE_POSITIONS = os.getenv("EMERGENCY_CLOSE_POSITIONS", "false").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
MT5_WINDOWS_HOST = os.getenv("MT5_WINDOWS_HOST", "").strip()
ALERT_COOLDOWN_SEC = float(os.getenv("ALERT_COOLDOWN_SEC", "300"))
ORCHESTRATOR_TELEGRAM_BOT_TOKEN = os.getenv("ORCHESTRATOR_TELEGRAM_BOT_TOKEN", "").strip()
ORCHESTRATOR_TELEGRAM_CHAT_ID = os.getenv("ORCHESTRATOR_TELEGRAM_CHAT_ID", "").strip()
DERIV_API_URL = os.getenv("DERIV_API_URL", "http://127.0.0.1:8012").strip()
ORCHESTRATOR_SERVICE_NAME = os.getenv("ORCHESTRATOR_SERVICE_NAME", "trading-orchestrator.service")

MT5_TELEMETRY_STALE_SEC = float(os.getenv("MT5_TELEMETRY_STALE_SEC", "20.0"))
MT5_RECONNECT_CYCLES = int(os.getenv("MT5_RECONNECT_CYCLES", "3"))
FEED_STALE_SEC = float(os.getenv("FEED_STALE_SEC", "900.0"))

__all__ = [
    "ALERT_COOLDOWN_SEC",
    "BASE_DIR",
    "BOT_CONFIGS",
    "CONTROL_PLANE_DB_PATH",
    "DERIV_API_URL",
    "EMERGENCY_CLOSE_POSITIONS",
    "FEED_STALE_SEC",
    "HUB_API_TOKEN",
    "MAX_DAILY_DD_USD",
    "MAX_ENGINE_DD_USD",
    "MT5_RECONNECT_CYCLES",
    "MT5_TELEMETRY_STALE_SEC",
    "MT5_WINDOWS_HOST",
    "ORCHESTRATOR_POLL_INTERVAL_SEC",
    "ORCHESTRATOR_SERVICE_NAME",
    "ORCHESTRATOR_TELEGRAM_BOT_TOKEN",
    "ORCHESTRATOR_TELEGRAM_CHAT_ID",
]
