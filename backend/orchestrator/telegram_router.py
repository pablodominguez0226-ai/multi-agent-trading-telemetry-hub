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

    async def send_message(
        self,
        text: str,
        chat_id: str | None = None,
        reply_markup: dict[str, Any] | None = None,
    ) -> bool:
        target_chat = str(chat_id or self.chat_id).strip()
        if self.standby or not target_chat:
            logger.info("[Telegram STANDBY] %s", text.replace("\n", " | "))
            return False
        payload: dict[str, Any] = {
            "chat_id": target_chat,
            "text": text[:4000],
            "disable_web_page_preview": True,
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        res = await asyncio.to_thread(
            self._api_call_sync,
            "sendMessage",
            payload,
            10.0,
        )
        return bool(res.get("ok"))

    async def edit_message(
        self,
        *,
        chat_id: str,
        message_id: int,
        text: str,
        reply_markup: dict[str, Any] | None = None,
    ) -> bool:
        if self.standby or not chat_id:
            return False
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": int(message_id),
            "text": text[:4000],
            "disable_web_page_preview": True,
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        res = await asyncio.to_thread(self._api_call_sync, "editMessageText", payload, 10.0)
        return bool(res.get("ok"))

    async def answer_callback(self, callback_query_id: str, text: str = "") -> bool:
        if self.standby or not callback_query_id:
            return False
        payload: dict[str, Any] = {"callback_query_id": str(callback_query_id)}
        if text:
            payload["text"] = text[:180]
        res = await asyncio.to_thread(self._api_call_sync, "answerCallbackQuery", payload, 5.0)
        return bool(res.get("ok"))

    async def notify_anomaly_event(self, anomaly: dict[str, Any], event_type: str) -> bool:
        """Apply anti-spam deduplication by fingerprint and dispatch alert only on NEW/ESCALATED/RESOLVED."""
        fp = str(anomaly.get("fingerprint") or anomaly.get("code") or "unknown")
        code = str(anomaly.get("code") or "").upper()
        eng = str(anomaly.get("engine") or "").lower()
        sev = str(anomaly.get("severity") or "INFO").upper()
        now = time.time()

        if event_type in {"NEW", "ESCALATED"} and code in {
            "MT5_OFFLINE",
            "MT5_BRIDGE_OFFLINE",
            "FEED_STALE",
            "MT5_LATENCY_HIGH",
        }:
            cp = self.store.get_control_plane()
            g_state = str(cp.get("global_state") or "RUNNING").upper()
            if g_state == "PAUSED" or (eng in {"btc", "gold", "deriv"} and not bool(cp.get(f"{eng}_enabled", 1))):
                return False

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
                    {
                        "offset": self._offset,
                        "timeout": 20,
                        "allowed_updates": ["message", "callback_query"],
                    },
                    25.0,
                )
                if res.get("ok"):
                    for upd in res.get("result") or []:
                        uid = int(upd.get("update_id", 0))
                        if uid >= self._offset:
                            self._offset = uid + 1
                        cb = upd.get("callback_query")
                        if isinstance(cb, dict):
                            await self._handle_callback_query(cb)
                            continue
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

        reply, markup = await self.dispatch_command(text)
        if reply:
            await self.send_message(reply, chat_id=incoming_chat_id, reply_markup=markup)

    async def _handle_callback_query(self, cb: dict[str, Any]) -> None:
        cb_id = str(cb.get("id") or "")
        cb_data = str(cb.get("data") or "").strip()
        msg = cb.get("message") or {}
        chat_id = str((msg.get("chat") or {}).get("id") or "").strip()
        message_id = msg.get("message_id")
        if not chat_id or chat_id != self.chat_id:
            if chat_id:
                logger.warning("Rejected Telegram callback from unauthorized chat_id=%s", chat_id)
            return

        feedback = "Actualizado"
        if cb_data == "pause:all":
            res = await self.execute_command("PAUSE_ALL", None, "telegram_btn")
            feedback = "3 motores pausados" if res.get("ok") else str(res.get("message") or "Error")
        elif cb_data == "resume:all":
            res = await self.execute_command("RESUME_ALL", None, "telegram_btn")
            feedback = "3 motores reanudados" if res.get("ok") else str(res.get("message") or "Error")
        elif cb_data.startswith("pause:"):
            eng = cb_data.split(":", 1)[1]
            try:
                norm = normalize_engine_name(eng)
                res = await self.execute_command("PAUSE_ENGINE", norm, "telegram_btn")
                feedback = f"{norm.upper()} pausado" if res.get("ok") else str(res.get("message") or "Error")
            except ValueError:
                feedback = "Motor inválido"
        elif cb_data.startswith("resume:"):
            eng = cb_data.split(":", 1)[1]
            try:
                norm = normalize_engine_name(eng)
                res = await self.execute_command("RESUME_ENGINE", norm, "telegram_btn")
                feedback = f"{norm.upper()} reanudado" if res.get("ok") else str(res.get("message") or "Error")
            except ValueError:
                feedback = "Motor inválido"
        elif cb_data == "fix:all":
            res = await self.execute_command("RECONCILE", None, "telegram_btn")
            feedback = "Reconciliado" if res.get("ok") else str(res.get("message") or "Error")
        elif cb_data == "status:refresh":
            feedback = "Estado actualizado"

        await self.answer_callback(cb_id, feedback)
        panel_text, markup = self._build_status_response()
        if message_id is not None:
            edited = await self.edit_message(
                chat_id=chat_id,
                message_id=int(message_id),
                text=panel_text,
                reply_markup=markup,
            )
            if not edited:
                await self.send_message(panel_text, chat_id=chat_id, reply_markup=markup)
        else:
            await self.send_message(panel_text, chat_id=chat_id, reply_markup=markup)

    async def dispatch_command_text(self, text: str) -> str:
        """Parse and execute a Telegram slash command returning text (reusable in tests)."""
        reply, _ = await self.dispatch_command(text)
        return reply

    async def dispatch_command(self, text: str) -> tuple[str, dict[str, Any] | None]:
        """Parse and execute a Telegram slash command returning (text, inline_markup)."""
        parts = text.strip().split()
        raw_cmd = parts[0].split("@", 1)[0].lower()
        arg = parts[1].lower() if len(parts) > 1 else None

        if raw_cmd in {"/status", "/status_all"}:
            return self._build_status_response()

        if raw_cmd == "/risk_status":
            return self._format_risk_status(), None

        if raw_cmd == "/pause_all":
            res = await self.execute_command("PAUSE_ALL", None, "telegram")
            panel, markup = self._build_status_response()
            return f"PAUSE_ALL: {res.get('message')}\n\n{panel}", markup

        if raw_cmd == "/resume_all":
            res = await self.execute_command("RESUME_ALL", None, "telegram")
            panel, markup = self._build_status_response()
            prefix = "RESUME_ALL" if res.get("ok") else "BLOQUEADO"
            return f"{prefix}: {res.get('message')}\n\n{panel}", markup

        if raw_cmd in {"/reconcile", "/fix"}:
            res = await self.execute_command("RECONCILE", None, "telegram")
            panel, markup = self._build_status_response()
            return f"RECONCILE: {res.get('message')}\n\n{panel}", markup

        if raw_cmd.startswith("/pause_") or raw_cmd.startswith("/resume_"):
            is_pause = raw_cmd.startswith("/pause_")
            eng_raw = raw_cmd.split("_", 1)[1]
            try:
                engine = normalize_engine_name(eng_raw)
            except ValueError:
                return f"Motor invalido '{eng_raw}'. Usa: btc, gold o deriv.", None
            action = "PAUSE_ENGINE" if is_pause else "RESUME_ENGINE"
            res = await self.execute_command(action, engine, "telegram")
            prefix = "OK" if res.get("ok") else "BLOQUEADO"
            panel, markup = self._build_status_response()
            return f"{prefix} ({engine.upper()}): {res.get('message')}\n\n{panel}", markup

        if raw_cmd in {"/pause", "/resume"}:
            if not arg:
                return f"Uso: {raw_cmd} <btc|gold|deriv>", None
            try:
                engine = normalize_engine_name(arg)
            except ValueError:
                return f"Motor invalido '{arg}'. Usa: btc, gold o deriv.", None
            action = "PAUSE_ENGINE" if raw_cmd == "/pause" else "RESUME_ENGINE"
            res = await self.execute_command(action, engine, "telegram")
            prefix = "OK" if res.get("ok") else "BLOQUEADO"
            panel, markup = self._build_status_response()
            return f"{prefix} ({engine.upper()}): {res.get('message')}\n\n{panel}", markup

        return (
            "Bot Maestro — Comandos disponibles:\n"
            "/status — Panel unificado y botones de control\n"
            "/pause_all | /resume_all\n"
            "/pause <btc|deriv|gold> | /resume <btc|deriv|gold>\n"
            "/pause_btc | /resume_btc | /pause_deriv | /resume_deriv | /pause_gold | /resume_gold\n"
            "/fix | /reconcile — Limpieza y reconciliación forzada\n"
            "/risk_status — Drawdown y PnL diario",
            self._build_status_keyboard(self.store.get_control_plane()),
        )

    def _build_status_keyboard(self, cp: dict[str, Any]) -> dict[str, Any]:
        global_paused = str(cp.get("global_state") or "RUNNING").upper() == "PAUSED"
        row1 = []
        for eng, label in (("btc", "BTC"), ("deriv", "DERIV"), ("gold", "GOLD")):
            enabled = bool(cp.get(f"{eng}_enabled", 1)) and not global_paused
            if enabled:
                row1.append({"text": f"⏸ {label}", "callback_data": f"pause:{eng}"})
            else:
                row1.append({"text": f"▶️ {label}", "callback_data": f"resume:{eng}"})
        row2 = [
            {"text": "⏸ Pause All", "callback_data": "pause:all"},
            {"text": "▶️ Resume All", "callback_data": "resume:all"},
        ]
        row3 = [
            {"text": "🔧 Fix / Reconcile", "callback_data": "fix:all"},
            {"text": "🔄 Actualizar", "callback_data": "status:refresh"},
        ]
        return {"inline_keyboard": [row1, row2, row3]}

    def _build_status_response(self) -> tuple[str, dict[str, Any]]:
        health = self.store.get_health_payload()
        text = self._format_status_all(health=health)
        markup = self._build_status_keyboard(health["control_plane"])
        return text, markup

    def _format_status_all(self, health: dict[str, Any] | None = None) -> str:
        health = health or self.store.get_health_payload()
        cp = health["control_plane"]
        hbs = health["heartbeats"]
        risk = health["aggregated_risk"]
        anomalies = health["active_anomalies"]
        now = time.time()
        g_state = str(cp.get("global_state") or "RUNNING").upper()
        lines = [
            f"ORQUESTADOR: {g_state} ({cp.get('state_reason') or 'OK'})",
            f"PnL Dia Total: ${risk['total_daily_pnl_usd']:+.2f} (Real: ${risk['daily_realized_pnl_usd']:+.2f} | Flot: ${risk['floating_pnl_usd']:+.2f}) | DD: ${risk['daily_drawdown_usd']:.2f}/${risk['max_daily_dd_usd']:.2f}",
        ]
        for eng in ("btc", "deriv", "gold"):
            hb = hbs.get(eng, {})
            meta = hb.get("meta") or {}
            svc_state = str(meta.get("systemd_state") or "unknown").lower()
            enabled = bool(cp.get(f"{eng}_enabled", 1))
            if svc_state != "active" and svc_state != "unknown":
                eng_state = "OFFLINE"
            elif g_state == "PAUSED" or not enabled or str(hb.get("status") or "").upper() == "PAUSED":
                eng_state = "PAUSED"
            elif not hb:
                eng_state = "OFFLINE"
            else:
                eng_state = str(hb.get("status") or "RUNNING").upper()

            mt5_ts = meta.get("mt5_ts")
            if isinstance(mt5_ts, (int, float)) and mt5_ts > 0:
                mt5_age_txt = f"{max(0, int(now - float(mt5_ts)))}s"
            else:
                mt5_age_txt = "N/A"
            er = (risk.get("per_engine") or {}).get(eng, {})
            eng_pnl = float(er.get("total_daily_pnl_usd") or 0.0)
            eng_anoms = [a.get("code") for a in anomalies if str(a.get("engine") or "").lower() == eng]
            anom_txt = ",".join(str(c) for c in eng_anoms) if eng_anoms else "0"
            lines.append(
                f"- {eng.upper()}: {eng_state} | mt5_age={mt5_age_txt} | "
                f"PnL=${eng_pnl:+.2f} | pos={hb.get('open_positions', 0)} pend={hb.get('pending_orders', 0)} | anom={anom_txt}"
            )
        other_anoms = [
            f"{a.get('engine', 'global')}:{a.get('code')}"
            for a in anomalies
            if str(a.get("engine") or "").lower() not in {"btc", "deriv", "gold"}
        ]
        lines.append(
            f"Anomalias activas: {len(anomalies)}" + (f" ({', '.join(other_anoms)})" if other_anoms else "")
        )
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
