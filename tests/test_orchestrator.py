from __future__ import annotations

import asyncio
import datetime as dt
import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from backend.adapters.base import ServiceHealth
from backend.config import BotTargetConfig
from backend.orchestrator.engine import OrchestratorEngine
from backend.orchestrator.store import ControlPlaneStore


class TestOrchestratorControlPlaneAndSelfHealing(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self.tmpdir.name)
        self.cp_db = self.tmp / "control_plane.db"
        self.btc_db = self.tmp / "btc.db"
        self.deriv_db = self.tmp / "deriv.db"
        self.gold_db = self.tmp / "gold.db"
        self._init_bot_dbs()

        self.store = ControlPlaneStore(db_path=self.cp_db, max_daily_dd_usd=1200.0, max_engine_dd_usd=600.0)
        self.engine = OrchestratorEngine(store=self.store)
        self.engine.telegram.standby = False
        self.engine.telegram.bot_token = "123:TEST"
        self.engine.telegram.chat_id = "7529457220"

        self.fake_configs = {
            "oro": BotTargetConfig("oro", "Oro", "XAUUSD", "gold-bot.service", self.gold_db, None, self.tmp / "oro.ks"),
            "btc": BotTargetConfig("btc", "BTC", "BTCUSD", "btc-trading.service", self.btc_db, None, self.tmp / "btc.ks"),
            "deriv": BotTargetConfig("deriv", "Deriv", "BOOM", "synth-hunter.service", self.deriv_db, None, self.tmp / "deriv.ks"),
        }

    async def asyncTearDown(self) -> None:
        self.tmpdir.cleanup()

    def _init_bot_dbs(self) -> None:
        now = time.time()
        conn = sqlite3.connect(self.btc_db)
        conn.executescript(
            """
            CREATE TABLE runtime_settings (key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE closed_trades (id INTEGER PRIMARY KEY, closed_at TEXT, net_pnl REAL, pnl_usd REAL);
            CREATE TABLE active_position (id INTEGER PRIMARY KEY, opened_at TEXT);
            CREATE TABLE armed_orders (id INTEGER PRIMARY KEY, created_at REAL, expires_at REAL, status TEXT);
            CREATE TABLE mt5_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT, action TEXT, side TEXT, lots REAL,
                sl_dist REAL, tp_dist REAL, limit_price REAL, sl_price REAL, tp_price REAL,
                close_pct REAL, expiry_ts REAL, status TEXT, ticket TEXT, fill_price REAL,
                retcode INTEGER, created_at REAL, updated_at REAL
            );
            """
        )
        conn.execute("INSERT INTO runtime_settings (key, value) VALUES ('trading_paused', '0')")
        conn.execute(
            "INSERT INTO runtime_settings (key, value) VALUES ('mt5_telemetry_json', ?)",
            (f'{{"ts": {now}, "has_position": false, "has_pending": false, "pos_profit": 0.0}}',),
        )
        conn.commit()
        conn.close()

        conn = sqlite3.connect(self.deriv_db)
        conn.executescript(
            """
            CREATE TABLE bot_settings (key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE pending_setups (
                id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, order_type TEXT,
                entry_price REAL, sl_price REAL, current_sl REAL, tp_price REAL,
                status TEXT, created_at INTEGER, closed_at INTEGER, ticket TEXT, lots REAL
            );
            CREATE TABLE mt5_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT, setup_id INTEGER, action TEXT,
                symbol TEXT, order_type TEXT, entry_price REAL, sl_price REAL,
                tp_price REAL, lots REAL, status TEXT, ticket TEXT, created_at INTEGER
            );
            """
        )
        conn.execute("INSERT INTO bot_settings (key, value) VALUES ('trading_paused', '0')")
        conn.execute("INSERT INTO bot_settings (key, value) VALUES ('mt5_auto', '1')")
        conn.execute("INSERT INTO bot_settings (key, value) VALUES ('mt5_telemetry_updated_at', ?)", (str(int(now)),))
        conn.execute(
            "INSERT INTO bot_settings (key, value) VALUES ('mt5_telemetry_json', ?)",
            ('{"open_positions": 0, "floating_pnl_usd": 0.0}',),
        )
        conn.commit()
        conn.close()

        conn = sqlite3.connect(self.gold_db)
        conn.executescript(
            """
            CREATE TABLE system_flags (key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT, status TEXT, pnl_usd REAL,
                closed_at TEXT, created_at TEXT, placed_at TEXT, cancel_reason TEXT, updated_at TEXT
            );
            CREATE TABLE mt5_commands (id INTEGER PRIMARY KEY AUTOINCREMENT, status TEXT, error_msg TEXT, created_at TEXT);
            """
        )
        conn.execute("INSERT INTO system_flags (key, value) VALUES ('paused', '0')")
        conn.commit()
        conn.close()

    async def test_telegram_commands_aliases_and_inline_status(self) -> None:
        with patch("backend.orchestrator.engine.BOT_CONFIGS", self.fake_configs), \
             patch("backend.orchestrator.engine.collect_systemd_health", new=AsyncMock(return_value=ServiceHealth(service_name="svc", active_state="active", sub_state="running", pid=100))):
            await self.engine.run_cycle()

            text, markup = await self.engine.telegram.dispatch_command("/status")
            self.assertIn("ORQUESTADOR: RUNNING", text)
            self.assertIn("BTC: RUNNING", text)
            self.assertIn("mt5_age=", text)
            self.assertNotIn("mt5_age=N/A\n- DERIV", text)
            self.assertIn("inline_keyboard", markup)
            callbacks = [btn["callback_data"] for row in markup["inline_keyboard"] for btn in row]
            self.assertIn("pause:btc", callbacks)
            self.assertIn("pause:all", callbacks)
            self.assertIn("fix:all", callbacks)

            # Granular pause alias /pause_btc leaves deriv and gold running
            reply, markup2 = await self.engine.telegram.dispatch_command("/pause_btc")
            self.assertIn("OK (BTC)", reply)
            cp = self.store.get_control_plane()
            self.assertEqual(cp["btc_enabled"], 0)
            self.assertEqual(cp["deriv_enabled"], 1)
            self.assertEqual(cp["gold_enabled"], 1)
            cb2 = [btn["callback_data"] for row in markup2["inline_keyboard"] for btn in row]
            self.assertIn("resume:btc", cb2)
            self.assertIn("pause:deriv", cb2)

    async def test_resume_one_step_unlocks_kill_switch_and_clears_transient_anomalies(self) -> None:
        self.store.update_control_plane(global_state="KILL_SWITCH", btc_enabled=0, gold_enabled=0, deriv_enabled=0)
        self.store.upsert_anomaly(
            fingerprint="CIRCUIT_BREAKER:drawdown",
            engine="all",
            severity="CRITICAL",
            code="CIRCUIT_BREAKER",
            title="CB",
            root_cause="DD",
            suggested_action="fix",
        )
        self.store.upsert_anomaly(
            fingerprint="ORDER_DESYNC:btc",
            engine="btc",
            severity="WARN",
            code="ORDER_DESYNC",
            title="Desync",
            root_cause="old",
            suggested_action="fix",
        )
        self.store.upsert_anomaly(
            fingerprint="BROKER_REJECT_LOOP:deriv",
            engine="deriv",
            severity="CRITICAL",
            code="BROKER_REJECT_LOOP",
            title="Rejects",
            root_cause="old",
            suggested_action="fix",
        )

        with patch("backend.orchestrator.engine.BOT_CONFIGS", self.fake_configs), \
             patch("backend.orchestrator.engine.collect_systemd_health", new=AsyncMock(return_value=ServiceHealth(service_name="svc", active_state="active", sub_state="running", pid=100))):
            res = await self.engine.execute_command("RESUME_ALL", issued_by="telegram")

        self.assertTrue(res["ok"])
        cp = self.store.get_control_plane()
        self.assertEqual(cp["global_state"], "RUNNING")
        self.assertEqual(cp["btc_enabled"], 1)
        self.assertEqual(cp["gold_enabled"], 1)
        self.assertEqual(cp["deriv_enabled"], 1)
        self.assertEqual(self.store.get_anomalies(active_only=True), [])

    async def test_smart_silence_when_paused_and_manual_pause_survives_auto_heal(self) -> None:
        # 1. Global PAUSED suppresses MT5_BRIDGE_OFFLINE and FEED_STALE even when Windows/MT5 are down
        await self.engine.execute_command("PAUSE_ALL", issued_by="telegram")
        conn = sqlite3.connect(self.btc_db)
        conn.execute("UPDATE runtime_settings SET value = '{}' WHERE key = 'mt5_telemetry_json'")
        conn.commit()
        conn.close()

        with patch("backend.orchestrator.engine.BOT_CONFIGS", self.fake_configs), \
             patch("backend.orchestrator.engine.collect_systemd_health", new=AsyncMock(return_value=ServiceHealth(service_name="svc", active_state="active", sub_state="running", pid=100))), \
             patch.object(self.engine, "_check_windows_host", new=AsyncMock(return_value=(False, "Host offline"))), \
             patch.object(self.engine.telegram, "send_message", new=AsyncMock(return_value=True)) as mock_tg:
            await self.engine.run_cycle()
            self.assertEqual(self.store.get_anomalies(active_only=True), [])
            mock_tg.assert_not_awaited()

        # 2. Resume all, then manually pause ONLY btc; simulate MT5_OFFLINE -> recovery -> btc stays paused!
        await self.engine.execute_command("RESUME_ALL", issued_by="telegram")
        await self.engine.execute_command("PAUSE_ENGINE", target_engine="btc", issued_by="telegram")
        self.store.update_control_plane(global_state="MT5_OFFLINE", deriv_enabled=0, gold_enabled=0, btc_enabled=0)
        self.engine._mt5_stable_since_mono = time.monotonic() - 21.0  # next stable cycle meets >=20s window

        now = time.time()
        conn = sqlite3.connect(self.btc_db)
        conn.execute(
            "UPDATE runtime_settings SET value = ? WHERE key = 'mt5_telemetry_json'",
            (f'{{"ts": {now}, "has_position": false, "has_pending": false}}',),
        )
        conn.commit()
        conn.close()

        with patch("backend.orchestrator.engine.BOT_CONFIGS", self.fake_configs), \
             patch("backend.orchestrator.engine.collect_systemd_health", new=AsyncMock(return_value=ServiceHealth(service_name="svc", active_state="active", sub_state="running", pid=100))), \
             patch.object(self.engine, "_check_windows_host", new=AsyncMock(return_value=(True, None))), \
             patch.object(self.engine.telegram, "send_message", new=AsyncMock(return_value=True)):
            await self.engine.run_cycle()

        cp = self.store.get_control_plane()
        self.assertEqual(cp["global_state"], "RUNNING")
        self.assertEqual(cp["btc_enabled"], 0)
        self.assertEqual(cp["deriv_enabled"], 1)
        self.assertEqual(cp["gold_enabled"], 1)

    async def test_auto_reconciles_expired_pending_order_before_escalating_order_desync(self) -> None:
        old_ts = time.time() - 100.0
        conn = sqlite3.connect(self.btc_db)
        conn.execute(
            "INSERT INTO armed_orders (id, created_at, expires_at, status) VALUES (1, ?, ?, 'ARMED')",
            (old_ts, old_ts + 10.0),
        )
        conn.commit()
        conn.close()

        with patch("backend.orchestrator.engine.BOT_CONFIGS", self.fake_configs), \
             patch("backend.orchestrator.engine.collect_systemd_health", new=AsyncMock(return_value=ServiceHealth(service_name="svc", active_state="active", sub_state="running", pid=100))), \
             patch.object(self.engine, "_check_windows_host", new=AsyncMock(return_value=(True, None))), \
             patch.object(self.engine.telegram, "notify_anomaly_event", new=AsyncMock(return_value=True)) as mock_anom:
            await self.engine.run_cycle()

        mock_anom.assert_not_awaited()
        self.assertEqual(self.store.get_anomalies(active_only=True), [])
        conn = sqlite3.connect(self.btc_db)
        st = conn.execute("SELECT status FROM armed_orders WHERE id = 1").fetchone()[0]
        conn.close()
        self.assertEqual(st, "EXPIRED")

    async def test_mt5_healthcheck_5s_timeout_and_3_consecutive_failures_debounce(self) -> None:
        fake_proc = MagicMock()
        fake_proc.returncode = 0
        fake_proc.communicate = AsyncMock(return_value=(b"", b""))
        with patch("backend.orchestrator.engine.MT5_WINDOWS_HOST", "100.80.54.13"), \
             patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=fake_proc)) as mock_exec:
            ok, reason = await self.engine._check_windows_host()
        self.assertTrue(ok)
        self.assertIsNone(reason)
        mock_exec.assert_awaited_once()
        cmd_args = mock_exec.call_args.args
        self.assertEqual(cmd_args[:5], ("ping", "-c", "1", "-W", "5"))

        # Cycles 1 & 2 fail -> must NOT trigger MT5_BRIDGE_OFFLINE yet
        with patch("backend.orchestrator.engine.BOT_CONFIGS", self.fake_configs), \
             patch("backend.orchestrator.engine.collect_systemd_health", new=AsyncMock(return_value=ServiceHealth(service_name="svc", active_state="active", sub_state="running", pid=100))), \
             patch.object(self.engine, "_check_windows_host", new=AsyncMock(return_value=(False, "Host Tailscale/Windows 100.80.54.13 no responde a ping"))), \
             patch.object(self.engine.telegram, "notify_anomaly_event", new=AsyncMock(return_value=True)) as mock_anom:
            await self.engine.run_cycle()
            await self.engine.run_cycle()
            self.assertEqual(self.store.get_control_plane()["global_state"], "RUNNING")
            self.assertEqual(self.store.get_anomalies(active_only=True), [])
            mock_anom.assert_not_awaited()

        # Transient recovery resets fail counter
        with patch("backend.orchestrator.engine.BOT_CONFIGS", self.fake_configs), \
             patch("backend.orchestrator.engine.collect_systemd_health", new=AsyncMock(return_value=ServiceHealth(service_name="svc", active_state="active", sub_state="running", pid=100))), \
             patch.object(self.engine, "_check_windows_host", new=AsyncMock(return_value=(True, None))):
            await self.engine.run_cycle()
        self.assertEqual(self.engine._mt5_fail_cycles, 0)

        # 3 consecutive failures -> triggers MT5_BRIDGE_OFFLINE & auto-pauses engines
        with patch("backend.orchestrator.engine.BOT_CONFIGS", self.fake_configs), \
             patch("backend.orchestrator.engine.collect_systemd_health", new=AsyncMock(return_value=ServiceHealth(service_name="svc", active_state="active", sub_state="running", pid=100))), \
             patch.object(self.engine, "_check_windows_host", new=AsyncMock(return_value=(False, "Host Tailscale/Windows 100.80.54.13 no responde a ping"))), \
             patch.object(self.engine.telegram, "notify_anomaly_event", new=AsyncMock(return_value=True)) as mock_anom:
            await self.engine.run_cycle()
            await self.engine.run_cycle()
            self.assertEqual(self.store.get_control_plane()["global_state"], "RUNNING")
            await self.engine.run_cycle()
            self.assertEqual(self.store.get_control_plane()["global_state"], "MT5_OFFLINE")
            active = self.store.get_anomalies(active_only=True)
            self.assertEqual(len(active), 1)
            self.assertEqual(active[0]["code"], "MT5_BRIDGE_OFFLINE")
            mock_anom.assert_awaited_once()

    async def test_mt5_20s_stability_to_resolve_and_120s_auto_heal_cooldown(self) -> None:
        clock = [1000.0]

        def _mono() -> float:
            return clock[0]

        with patch("backend.orchestrator.engine.BOT_CONFIGS", self.fake_configs), \
             patch("backend.orchestrator.engine.time.monotonic", side_effect=_mono), \
             patch("backend.orchestrator.engine.collect_systemd_health", new=AsyncMock(return_value=ServiceHealth(service_name="svc", active_state="active", sub_state="running", pid=100))), \
             patch.object(self.engine.telegram, "notify_anomaly_event", new=AsyncMock(return_value=True)) as mock_anom, \
             patch.object(self.engine.telegram, "send_message", new=AsyncMock(return_value=True)) as mock_msg:

            # Trip MT5_OFFLINE with 3 consecutive failures
            with patch.object(self.engine, "_check_windows_host", new=AsyncMock(return_value=(False, "Host down"))):
                for _ in range(3):
                    await self.engine.run_cycle()
            self.assertEqual(self.store.get_control_plane()["global_state"], "MT5_OFFLINE")
            self.assertEqual(mock_anom.await_args_list[-1].args[1], "NEW")

            # Recover at t=1000, check at t=1010 (<20s): must NOT resolve or auto-heal yet
            with patch.object(self.engine, "_check_windows_host", new=AsyncMock(return_value=(True, None))):
                await self.engine.run_cycle()
                clock[0] = 1010.0
                await self.engine.run_cycle()
            self.assertEqual(self.store.get_control_plane()["global_state"], "MT5_OFFLINE")
            self.assertEqual(len(self.store.get_anomalies(active_only=True)), 1)
            mock_msg.assert_not_awaited()

            # Flap down briefly at t=1012 resets stability timer
            with patch.object(self.engine, "_check_windows_host", new=AsyncMock(return_value=(False, "Flap"))):
                clock[0] = 1012.0
                await self.engine.run_cycle()
            self.assertIsNone(self.engine._mt5_stable_since_mono)

            # Recover at t=1014 -> still stabilizing at t=1030 (16s < 20s) -> resolved at t=1035 (21s >= 20s)
            with patch.object(self.engine, "_check_windows_host", new=AsyncMock(return_value=(True, None))):
                clock[0] = 1014.0
                await self.engine.run_cycle()
                clock[0] = 1030.0
                await self.engine.run_cycle()
                self.assertEqual(self.store.get_control_plane()["global_state"], "MT5_OFFLINE")
                clock[0] = 1035.0
                await self.engine.run_cycle()

            self.assertEqual(self.store.get_control_plane()["global_state"], "RUNNING")
            self.assertEqual(self.store.get_anomalies(active_only=True), [])
            self.assertEqual(mock_anom.await_args_list[-1].args[1], "RESOLVED")
            self.assertEqual(mock_msg.await_count, 1)

            # Second drop at t=1050 (3 failures) -> stable from t=1060..1085 (>=20s), but within 120s cooldown!
            with patch.object(self.engine, "_check_windows_host", new=AsyncMock(return_value=(False, "Down 2"))):
                clock[0] = 1050.0
                for _ in range(3):
                    await self.engine.run_cycle()
            self.assertEqual(self.store.get_control_plane()["global_state"], "MT5_OFFLINE")

            with patch.object(self.engine, "_check_windows_host", new=AsyncMock(return_value=(True, None))):
                clock[0] = 1060.0
                await self.engine.run_cycle()
                clock[0] = 1085.0  # 25s stable, but only 50s since last auto-heal at t=1035
                await self.engine.run_cycle()
                self.assertEqual(self.store.get_control_plane()["global_state"], "MT5_OFFLINE")
                self.assertEqual(mock_msg.await_count, 1)

                clock[0] = 1156.0  # 121s since t=1035 -> cooldown satisfied
                await self.engine.run_cycle()
                self.assertEqual(self.store.get_control_plane()["global_state"], "RUNNING")
                self.assertEqual(mock_msg.await_count, 2)

    async def test_gold_feed_stale_separates_heartbeat_and_excludes_rollover(self) -> None:
        gold_log = self.tmp / "gold_bot.log"
        gold_log.write_text("old log\n", encoding="utf-8")
        # Tuesday 01:30 UTC (22:30 UTC-3) -> inside default GOLD rollover (00:55 - 03:05 UTC)
        rollover_now = dt.datetime(2026, 12, 8, 1, 30, 0, tzinfo=dt.timezone.utc).timestamp()
        # Tuesday 14:00 UTC -> outside rollover, active London/NY market
        active_now = dt.datetime(2026, 12, 8, 14, 0, 0, tzinfo=dt.timezone.utc).timestamp()

        os.utime(gold_log, (rollover_now - 3600.0, rollover_now - 3600.0))
        gold_cfg = BotTargetConfig("oro", "Oro", "XAUUSD", "gold-bot.service", self.gold_db, gold_log, self.tmp / "oro.ks")
        configs = {**self.fake_configs, "oro": gold_cfg}

        # 1. During rollover with alive process heartbeat and stale candle/log -> NO FEED_STALE
        self.store.upsert_heartbeat(
            engine="gold",
            pid=100,
            last_heartbeat_ts=rollover_now - 5.0,
            loop_latency_ms=10.0,
            floating_pnl_usd=0.0,
            daily_realized_pnl_usd=0.0,
            open_positions=0,
            pending_orders=0,
            status="RUNNING",
            meta={
                "process_heartbeat_ts": rollover_now - 5.0,
                "last_candle_ts": rollover_now - 2400.0,
                "last_tick_ts": rollover_now - 2400.0,
                "mt5_ts": rollover_now - 5.0,
            },
        )
        with patch("backend.orchestrator.engine.BOT_CONFIGS", configs), \
             patch("backend.orchestrator.engine.time.time", return_value=rollover_now), \
             patch("backend.orchestrator.engine.collect_systemd_health", new=AsyncMock(return_value=ServiceHealth(service_name="svc", active_state="active", sub_state="running", pid=100))), \
             patch.object(self.engine, "_check_windows_host", new=AsyncMock(return_value=(True, None))):
            # Keep btc & deriv telemetry fresh at rollover_now
            for dbp, tbl, key, val in (
                (self.btc_db, "runtime_settings", "mt5_telemetry_json", f'{{"ts": {rollover_now}, "has_position": false, "has_pending": false}}'),
                (self.deriv_db, "bot_settings", "mt5_telemetry_updated_at", str(int(rollover_now))),
            ):
                c = sqlite3.connect(dbp)
                c.execute(f"UPDATE {tbl} SET value = ? WHERE key = ?", (val, key))
                c.commit()
                c.close()

            await self.engine.run_cycle()
            self.assertEqual(self.store.get_anomalies(active_only=True), [])
            hb_gold = self.store.get_heartbeats()["gold"]
            self.assertAlmostEqual(hb_gold["last_heartbeat_ts"], rollover_now - 5.0, places=1)

        # 2. Outside rollover (14:00 UTC), fresh process heartbeat + fresh candle/tick even if log is old -> NO FEED_STALE
        self.store.upsert_heartbeat(
            engine="gold",
            pid=100,
            last_heartbeat_ts=active_now - 4.0,
            loop_latency_ms=10.0,
            floating_pnl_usd=0.0,
            daily_realized_pnl_usd=0.0,
            open_positions=0,
            pending_orders=0,
            status="RUNNING",
            meta={
                "process_heartbeat_ts": active_now - 4.0,
                "last_candle_ts": active_now - 300.0,
                "last_tick_ts": active_now - 4.0,
                "mt5_ts": active_now - 4.0,
            },
        )
        with patch("backend.orchestrator.engine.BOT_CONFIGS", configs), \
             patch("backend.orchestrator.engine.time.time", return_value=active_now), \
             patch("backend.orchestrator.engine.collect_systemd_health", new=AsyncMock(return_value=ServiceHealth(service_name="svc", active_state="active", sub_state="running", pid=100))), \
             patch.object(self.engine, "_check_windows_host", new=AsyncMock(return_value=(True, None))):
            for dbp, tbl, key, val in (
                (self.btc_db, "runtime_settings", "mt5_telemetry_json", f'{{"ts": {active_now}, "has_position": false, "has_pending": false}}'),
                (self.deriv_db, "bot_settings", "mt5_telemetry_updated_at", str(int(active_now))),
            ):
                c = sqlite3.connect(dbp)
                c.execute(f"UPDATE {tbl} SET value = ? WHERE key = ?", (val, key))
                c.commit()
                c.close()

            await self.engine.run_cycle()
            self.assertEqual(self.store.get_anomalies(active_only=True), [])

        # 3. Outside rollover (14:00 UTC), stale candle/tick (>900s) -> triggers FEED_STALE:gold
        self.store.upsert_heartbeat(
            engine="gold",
            pid=100,
            last_heartbeat_ts=active_now - 4.0,
            loop_latency_ms=10.0,
            floating_pnl_usd=0.0,
            daily_realized_pnl_usd=0.0,
            open_positions=0,
            pending_orders=0,
            status="RUNNING",
            meta={
                "process_heartbeat_ts": active_now - 4.0,
                "last_candle_ts": active_now - 1200.0,
                "last_tick_ts": active_now - 1200.0,
                "mt5_ts": active_now - 4.0,
            },
        )
        with patch("backend.orchestrator.engine.BOT_CONFIGS", configs), \
             patch("backend.orchestrator.engine.time.time", return_value=active_now), \
             patch("backend.orchestrator.engine.collect_systemd_health", new=AsyncMock(return_value=ServiceHealth(service_name="svc", active_state="active", sub_state="running", pid=100))), \
             patch.object(self.engine, "_check_windows_host", new=AsyncMock(return_value=(True, None))), \
             patch.object(self.engine.telegram, "notify_anomaly_event", new=AsyncMock(return_value=True)):
            await self.engine.run_cycle()
            anoms = self.store.get_anomalies(active_only=True)
            self.assertTrue(any(a["fingerprint"] == "FEED_STALE:gold" for a in anoms))

    async def test_post_reconnect_15s_grace_window_and_duplicate_exposure_guard(self) -> None:
        clock = [2000.0]

        def _mono() -> float:
            return clock[0]

        now = time.time()
        # 1. Simular transición MT5_OFFLINE -> RUNNING y una orden activa en BTC que aún está reconciliando
        self.store.update_control_plane(global_state="MT5_OFFLINE", btc_enabled=0, gold_enabled=0, deriv_enabled=0)
        self.engine._mt5_stable_since_mono = 1979.0  # 21s estable -> dispara auto-heal a RUNNING en t=2000.0
        self.engine._last_auto_heal_mono = None

        conn = sqlite3.connect(self.btc_db)
        conn.execute(
            "INSERT INTO active_position (id, opened_at) VALUES (1, ?)",
            (dt.datetime.fromtimestamp(now - 60, tz=dt.timezone.utc).isoformat(),),
        )
        conn.execute(
            "UPDATE runtime_settings SET value = ? WHERE key = 'mt5_telemetry_json'",
            (f'{{"ts": {now}, "has_position": false, "has_pending": false, "pos_profit": 0.0}}',),
        )
        conn.commit()
        conn.close()

        with patch("backend.orchestrator.engine.BOT_CONFIGS", self.fake_configs), \
             patch("backend.orchestrator.engine.time.monotonic", side_effect=_mono), \
             patch("backend.orchestrator.engine.time.time", return_value=now), \
             patch("backend.orchestrator.engine.collect_systemd_health", new=AsyncMock(return_value=ServiceHealth(service_name="svc", active_state="active", sub_state="running", pid=100))), \
             patch.object(self.engine, "_check_windows_host", new=AsyncMock(return_value=(True, None))), \
             patch.object(self.engine.telegram, "notify_anomaly_event", new=AsyncMock(return_value=True)), \
             patch.object(self.engine.telegram, "send_message", new=AsyncMock(return_value=True)):
            # En t=2000.0 se recupera a RUNNING y otorga ventana de gracia de 15s (hasta t=2015.0)
            await self.engine.run_cycle()
            self.assertEqual(self.store.get_control_plane()["global_state"], "RUNNING")
            self.assertTrue(self.engine.is_in_reconcile_grace(clock[0]))

            # En t=2010.0 (< 15s): dentro de gracia, NO emite ORDER_DESYNC todavía
            clock[0] = 2010.0
            await self.engine.run_cycle()
            anoms_during_grace = self.store.get_anomalies(active_only=True)
            self.assertFalse(any(a["code"] == "ORDER_DESYNC" for a in anoms_during_grace))

            # En t=2016.0 (> 15s): fuera de gracia, sí escala ORDER_DESYNC si la desincronización persiste
            clock[0] = 2016.0
            await self.engine.run_cycle()
            anoms_after_grace = self.store.get_anomalies(active_only=True)
            self.assertTrue(any(a["fingerprint"] == "ORDER_DESYNC:btc" for a in anoms_after_grace))

            # Limpiar active_position de BTC para probar DUPLICATE_EXPOSURE_GUARD limpio
            conn = sqlite3.connect(self.btc_db)
            conn.execute("DELETE FROM active_position")
            conn.commit()
            conn.close()

            # 2. Simular exposición duplicada (>1 orden/posición activa en el mismo símbolo) en DERIV (BOOM1000) y BTC (BTCUSD)
            conn_d = sqlite3.connect(self.deriv_db)
            conn_d.execute(
                "INSERT INTO pending_setups (symbol, order_type, entry_price, sl_price, current_sl, tp_price, status, created_at, ticket, lots) "
                "VALUES ('BOOM1000', 'BUY LIMIT', 10000.0, 9980.0, 9980.0, 10050.0, 'PENDING', ?, '1001', 0.2)",
                (int(now),),
            )
            conn_d.execute(
                "INSERT INTO pending_setups (symbol, order_type, entry_price, sl_price, current_sl, tp_price, status, created_at, ticket, lots) "
                "VALUES ('BOOM1000', 'BUY LIMIT', 10005.0, 9985.0, 9985.0, 10055.0, 'TRIGGERED', ?, '1002', 0.2)",
                (int(now),),
            )
            conn_d.commit()
            conn_d.close()

            conn_b = sqlite3.connect(self.btc_db)
            conn_b.execute(
                "UPDATE runtime_settings SET value = ? WHERE key = 'mt5_telemetry_json'",
                (f'{{"ts": {now}, "has_position": true, "has_pending": true, "pos_profit": 5.0}}',),
            )
            conn_b.commit()
            conn_b.close()

            await self.engine.run_cycle()

            anoms_dup = self.store.get_anomalies(active_only=True)
            fps_dup = {a["fingerprint"] for a in anoms_dup}
            self.assertIn("DUPLICATE_EXPOSURE_GUARD:deriv:BOOM1000", fps_dup)
            self.assertIn("DUPLICATE_EXPOSURE_GUARD:btc:BTCUSD", fps_dup)

            # Verificar que pausó nuevas entradas del símbolo en DERIV (excluded_symbols) y BTC (btc_enabled=0)
            conn_d = sqlite3.connect(self.deriv_db)
            excl = conn_d.execute("SELECT value FROM bot_settings WHERE key = 'excluded_symbols'").fetchone()
            conn_d.close()
            self.assertIsNotNone(excl)
            self.assertIn("BOOM1000", excl[0].split(","))
            self.assertEqual(self.store.get_control_plane()["btc_enabled"], 0)


if __name__ == "__main__":
    unittest.main()
