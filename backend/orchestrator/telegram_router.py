"""Unified Telegram Command & Anti-Spam Alert Router for the Orchestrator."""

from __future__ import annotations

import asyncio
import json
import logging
import time
import urllib.error
import urllib.request
from typing import Any, Awaitable, Callable

from backend.orchestrator.config import (
    ALERT_COOLDOWN_SEC,
    ORCHESTRATOR_TELEGRAM_BOT_TOKEN,
    ORCHESTRATOR_TELEGRAM_CHAT_ID,
)
from backend.orchestrator.store import ControlPlaneStore
from sdk.control_client import normalize_engine_name

logger = logging.getLogger("orchestrator.telegram")

_SEV_RANK = {"INFO": 1, "WARN": 2, "CRITICAL": 3}

CommandCallback = Callable[[str, str | None, str], Awaitable[dict[str, Any]]]


class TelegramRouter:
    """Single Telegram bot router with STANDBY mode, long-polling, and anti-spam deduplication."""

    def __init__(
        self,
        store: ControlPlaneStore,
        execute_command: CommandCallback,
        bot_token: str = ORCHESTRATOR_TELEGRAM_BOT_TOKEN,
        chat_id: str = ORCHESTRATOR_TELEGRAM_CHAT_ID,
        cooldown_sec: float = ALERT_COOLDOWN_SEC,
    ) -> None:
        self.store = store
        self.execute_command = execute_command
        self.bot_token = bot_token.strip()
        self.chat_id = str(chat_id).strip()
        self.cooldown_sec = max(0.0, float(cooldown_sec))

        self.standby = not (self.bot_token and self.chat_id)
        self._offset: int = 0
        self._task: asyncio.Task | None = None
        # fingerprint -> (last_sent_ts, last_severity)
        self._alert_cache: dict[str, tuple[float, str]] = {}

    @property
    def mode(self) -> str:
        return "STANDBY" if self.standby else "ACTIVE"

    def start(self) -> None:
        if self.standby:
            logger.info("TelegramRouter started in STANDBY mode (token/chat_id not configured)")
            return
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._poll_loop())
            logger.info("TelegramRouter long-polling started for chat_id=%s", self.chat_id)

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    def _api_call_sync(self, method: str, payload: dict[str, Any], timeout: float = 15.0) -> dict[str, Any]:
        url = f"https://api.telegram.org/bot{self.bot_token}/{method}"
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return json.loads(raw)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace") if exc.fp else str(exc)
            logger.warning("Telegram HTTP error on %s: %s %s", method, exc.code, detail[:250])
            return {"ok": False, "error": detail}
        except Exception as exc:
            logger.warning("Telegram request error on %s: %s", method, exc)
            return {"ok": False, "error": str(exc)}

    async def send_message(self, text: str, chat_id: str | None = None) -> bool:
        target_chat = str(chat_id or self.chat_id).strip()
        if self.standby or not target_chat:
            logger.info("[Telegram STANDBY] %s", text.replace("\n", " | "))
            return False
        res = await asyncio.to_thread(
            self._api_call_sync,
            "sendMessage",
            {
                "chat_id": target_chat,
                "text": text[:4000],
                "disable_web_page_preview": True,
            },
            10.0,
        )
        return bool(res.get("ok"))

    async def notify_anomaly_event(self, anomaly: dict[str, Any], event_type: str) -> bool:
        """Apply anti-spam deduplication by fingerprint and dispatch alert only on NEW/ESCALATED/RESOLVED."""
        fp = str(anomaly.get("fingerprint") or anomaly.get("code") or "unknown")
        sev = str(anomaly.get("severity") or "INFO").upper()
        now = time.time()

        if event_type == "RESOLVED":
            self._alert_cache.pop(fp, None)
            msg = (
                f"[RESOLVED] {anomaly.get('code')} ({anomaly.get('engine', 'global').upper()})\n"
                f"Titulo: {anomaly.get('title')}\n"
                f"Ultima vez: {anomaly.get('last_seen_at')}"
            )
            return await self.send_message(msg)

        cached = self._alert_cache.get(fp)
        if cached is not None:
            last_ts, last_sev = cached
            escalated = _SEV_RANK.get(sev, 1) > _SEV_RANK.get(last_sev, 1)
            if event_type != "ESCALATED" and not escalated and (now - last_ts) < self.cooldown_sec:
                return False

        self._alert_cache[fp] = (now, sev)
        prefix = "ESCALATED" if event_type == "ESCALATED" else "ALERT"
        msg = (
            f"[{prefix} · {sev}] {anomaly.get('code')} ({str(anomaly.get('engine') or 'global').upper()})\n"
            f"Titulo: {anomaly.get('title')}\n"
            f"Causa raiz: {anomaly.get('root_cause')}\n"
            f"Accion sugerida: {anomaly.get('suggested_action')}"
        )
        return await self.send_message(msg)

    async def _poll_loop(self) -> None:
        while True:
            try:
                res = await asyncio.to_thread(
                    self._api_call_sync,
                    "getUpdates",
                    {"offset": self._offset, "timeout": 20, "allowed_updates": ["message"]},
                    25.0,
                )
                if res.get("ok"):
                    for upd in res.get("result") or []:
                        uid = int(upd.get("update_id", 0))
                        if uid >= self._offset:
                            self._offset = uid + 1
                        msg = upd.get("message") or {}
                        await self._handle_message(msg)
                else:
                    await asyncio.sleep(3.0)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Telegram poll exception: %s", exc)
                await asyncio.sleep(3.0)

    async def _handle_message(self, msg: dict[str, Any]) -> None:
        chat = msg.get("chat") or {}
        incoming_chat_id = str(chat.get("id") or "").strip()
        if not incoming_chat_id or incoming_chat_id != self.chat_id:
            if incoming_chat_id:
                logger.warning("Rejected Telegram command from unauthorized chat_id=%s", incoming_chat_id)
            return

        text = str(msg.get("text") or "").strip()
        if not text.startswith("/"):
            return

        reply = await self.dispatch_command_text(text)
        if reply:
            await self.send_message(reply, chat_id=incoming_chat_id)

    async def dispatch_command_text(self, text: str) -> str:
        """Parse and execute a Telegram slash command (also reusable in tests)."""
        parts = text.strip().split()
        raw_cmd = parts[0].split("@", 1)[0].lower()
        arg = parts[1].lower() if len(parts) > 1 else None

        if raw_cmd == "/status_all":
            return self._format_status_all()

        if raw_cmd == "/risk_status":
            return self._format_risk_status()

        if raw_cmd == "/pause_all":
            res = await self.execute_command("PAUSE_ALL", None, "telegram")
            return f"PAUSE_ALL: {res.get('message')}"

        if raw_cmd == "/resume_all":
            res = await self.execute_command("RESUME_ALL", None, "telegram")
            if not res.get("ok"):
                return f"BLOQUEADO: {res.get('message')}"
            return f"RESUME_ALL: {res.get('message')}"

        if raw_cmd == "/reconcile":
            res = await self.execute_command("RECONCILE", None, "telegram")
            return f"RECONCILE: {res.get('message')}"

        if raw_cmd in {"/pause", "/resume"}:
            if not arg:
                return f"Uso: {raw_cmd} <btc|gold|deriv>"
            try:
                engine = normalize_engine_name(arg)
            except ValueError:
                return f"Motor invalido '{arg}'. Usa: btc, gold o deriv."
            action = "PAUSE_ENGINE" if raw_cmd == "/pause" else "RESUME_ENGINE"
            res = await self.execute_command(action, engine, "telegram")
            prefix = "OK" if res.get("ok") else "BLOQUEADO"
            return f"{prefix} ({engine.upper()}): {res.get('message')}"

        return (
            "Comandos disponibles:\n"
            "/status_all\n"
            "/pause_all | /resume_all\n"
            "/pause <btc|gold|deriv> | /resume <btc|gold|deriv>\n"
            "/risk_status\n"
            "/reconcile"
        )

    def _format_status_all(self) -> str:
        health = self.store.get_health_payload()
        cp = health["control_plane"]
        hbs = health["heartbeats"]
        anomalies = health["active_anomalies"]
        lines = [
            f"ORQUESTADOR: {cp.get('global_state')} ({cp.get('state_reason') or 'OK'})",
            f"Habilitados: BTC={bool(cp.get('btc_enabled'))} | GOLD={bool(cp.get('gold_enabled'))} | DERIV={bool(cp.get('deriv_enabled'))}",
        ]
        for eng in ("gold", "btc", "deriv"):
            hb = hbs.get(eng, {})
            meta = hb.get("meta") or {}
            svc_state = meta.get("systemd_state", "unknown")
            mt5_lat = meta.get("mt5_latency_ms")
            lat_txt = f"{mt5_lat:.0f}ms" if isinstance(mt5_lat, (int, float)) else "n/a"
            lines.append(
                f"- {eng.upper()}: svc={svc_state} | st={hb.get('status', 'UNKNOWN')} | "
                f"pos={hb.get('open_positions', 0)} | pend={hb.get('pending_orders', 0)} | MT5_lat={lat_txt}"
            )
        lines.append(f"Anomalias activas: {len(anomalies)}")
        return "\n".join(lines)

    def _format_risk_status(self) -> str:
        health = self.store.get_health_payload()
        r = health["aggregated_risk"]
        lines = [
            f"RIESGO DIARIO AGREGADO",
            f"Realizado: ${r['daily_realized_pnl_usd']:.2f} | Flotante: ${r['floating_pnl_usd']:.2f}",
            f"Total Dia: ${r['total_daily_pnl_usd']:.2f} | Drawdown: ${r['daily_drawdown_usd']:.2f} / ${r['max_daily_dd_usd']:.2f} ({r['dd_utilization_pct']:.1f}%)",
            f"Limite por motor: ${r['max_engine_dd_usd']:.2f}",
        ]
        for eng, er in r["per_engine"].items():
            lines.append(
                f"- {eng.upper()}: dia=${er['total_daily_pnl_usd']:.2f} (real=${er['daily_realized_pnl_usd']:.2f}, flot=${er['floating_pnl_usd']:.2f}) | DD=${er['drawdown_usd']:.2f}"
            )
        return "\n".join(lines)
