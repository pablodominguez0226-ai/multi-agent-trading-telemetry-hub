"""Configuration and environment loading for trading-hub-3d."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = BASE_DIR / ".env"
FLAGS_DIR = Path(os.getenv("FLAGS_DIR", str(BASE_DIR / "flags")))
FRONTEND_DIST_DIR = BASE_DIR / "frontend" / "dist"


def _ensure_env_file() -> str:
    """Load .env and auto-generate HUB_API_TOKEN if missing."""
    FLAGS_DIR.mkdir(parents=True, exist_ok=True)
    load_dotenv(ENV_PATH, override=False)

    token = os.getenv("HUB_API_TOKEN", "").strip()
    if not token:
        token = secrets.token_urlsafe(32)
        os.environ["HUB_API_TOKEN"] = token
        existing = ENV_PATH.read_text(encoding="utf-8") if ENV_PATH.is_file() else ""
        lines = [ln for ln in existing.splitlines() if not ln.startswith("HUB_API_TOKEN=")]
        lines.append(f"HUB_API_TOKEN={token}")
        ENV_PATH.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return token


HUB_API_TOKEN = _ensure_env_file()
HUB_HOST = os.getenv("HUB_HOST", "0.0.0.0")
HUB_PORT = int(os.getenv("HUB_PORT", "8090"))
WS_PUSH_INTERVAL_SEC = float(os.getenv("WS_PUSH_INTERVAL_SEC", "1.5"))


@dataclass(frozen=True)
class BotTargetConfig:
    """Static definition of a monitored trading bot."""

    bot_id: str
    display_name: str
    symbol_group: str
    service_name: str
    db_path: Path
    log_path: Path | None
    killswitch_flag: Path


BOT_CONFIGS: dict[str, BotTargetConfig] = {
    "oro": BotTargetConfig(
        bot_id="oro",
        display_name="Oro XAUUSD",
        symbol_group="XAUUSD",
        service_name=os.getenv("GOLD_SERVICE_NAME", "gold-bot.service"),
        db_path=Path(os.getenv("GOLD_DB_PATH", "/path/to/oro/data/gold_trades.db")),
        log_path=Path(os.getenv("GOLD_LOG_PATH", "/path/to/oro/logs/gold_bot.log")),
        killswitch_flag=FLAGS_DIR / "oro.killswitch",
    ),
    "btc": BotTargetConfig(
        bot_id="btc",
        display_name="BTC Futures",
        symbol_group="BTCUSDT / BTCUSD",
        service_name=os.getenv("BTC_SERVICE_NAME", "btc-trading.service"),
        db_path=Path(os.getenv("BTC_DB_PATH", "/path/to/btc-trading-agents/data/trading_bot.db")),
        log_path=Path(os.getenv("BTC_LOG_PATH", "/path/to/btc-trading-agents/logs/antigravity_core.log")),
        killswitch_flag=FLAGS_DIR / "btc.killswitch",
    ),
    "deriv": BotTargetConfig(
        bot_id="deriv",
        display_name="Deriv Boom & Crash",
        symbol_group="BOOM / CRASH",
        service_name=os.getenv("SYNTH_SERVICE_NAME", "synth-hunter.service"),
        db_path=Path(os.getenv("SYNTH_DB_PATH", "/path/to/synth_hunter/synth_orders.db")),
        log_path=None,  # Uses systemd journal (journalctl -u synth-hunter)
        killswitch_flag=FLAGS_DIR / "deriv.killswitch",
    ),
}
