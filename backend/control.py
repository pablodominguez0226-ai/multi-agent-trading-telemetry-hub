"""Protected administrative control router (systemctl + kill-switch)."""

from __future__ import annotations

import asyncio
import hmac
import time
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, status

from backend.adapters.base import collect_systemd_health
from backend.config import BOT_CONFIGS, HUB_API_TOKEN
from backend.models import ControlResponse

router = APIRouter(prefix="/api/control", tags=["control"])

BotId = Literal["oro", "btc", "deriv"]
ControlAction = Literal["start", "stop", "restart", "killswitch"]


def verify_api_token(x_api_token: str | None = Header(default=None, alias="X-API-Token")) -> None:
    """Validate X-API-Token against HUB_API_TOKEN in constant time."""
    if not x_api_token or not hmac.compare_digest(x_api_token.strip(), HUB_API_TOKEN):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Token",
        )


async def _run_sudo_systemctl(verb: str, service_name: str) -> tuple[bool, str]:
    """Execute `sudo -n systemctl <verb> <service>` without shell interpolation."""
    proc = await asyncio.create_subprocess_exec(
        "sudo",
        "-n",
        "systemctl",
        verb,
        service_name,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=15.0)
    if proc.returncode == 0:
        return True, (stdout.decode("utf-8", errors="replace").strip() or f"systemctl {verb} {service_name} OK")
    err_msg = stderr.decode("utf-8", errors="replace").strip() or stdout.decode("utf-8", errors="replace").strip()
    return False, err_msg or f"systemctl {verb} exited with code {proc.returncode}"


@router.post("/{bot}/{action}", response_model=ControlResponse, dependencies=[Depends(verify_api_token)])
async def control_bot(bot: BotId, action: ControlAction) -> ControlResponse:
    """Start, stop, restart, or toggle kill-switch on a trading bot service."""
    cfg = BOT_CONFIGS[bot]

    if action == "killswitch":
        currently_killed = cfg.killswitch_flag.exists()
        if not currently_killed:
            cfg.killswitch_flag.write_text(f"activated_at={time.time()}\nservice={cfg.service_name}\n", encoding="utf-8")
            ok, msg = await _run_sudo_systemctl("stop", cfg.service_name)
            health = await collect_systemd_health(cfg.service_name, cfg.killswitch_flag)
            if not ok:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"Kill-switch flag created, but systemctl stop failed: {msg}",
                )
            return ControlResponse(
                ok=True,
                bot=bot,
                action=action,
                service=cfg.service_name,
                killswitch_active=True,
                message=f"Kill-Switch ACTIVATED: {cfg.service_name} stopped",
                active_state=health.active_state,
            )

        # Toggle off kill-switch and start service back up
        cfg.killswitch_flag.unlink(missing_ok=True)
        ok, msg = await _run_sudo_systemctl("start", cfg.service_name)
        health = await collect_systemd_health(cfg.service_name, cfg.killswitch_flag)
        if not ok:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Kill-switch flag cleared, but systemctl start failed: {msg}",
            )
        return ControlResponse(
            ok=True,
            bot=bot,
            action=action,
            service=cfg.service_name,
            killswitch_active=False,
            message=f"Kill-Switch RELEASED: {cfg.service_name} started",
            active_state=health.active_state,
        )

    # Clear kill-switch flag when explicitly starting or restarting
    if action in {"start", "restart"}:
        cfg.killswitch_flag.unlink(missing_ok=True)

    ok, msg = await _run_sudo_systemctl(action, cfg.service_name)
    health = await collect_systemd_health(cfg.service_name, cfg.killswitch_flag)
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=msg,
        )

    return ControlResponse(
        ok=True,
        bot=bot,
        action=action,
        service=cfg.service_name,
        killswitch_active=cfg.killswitch_flag.exists(),
        message=msg,
        active_state=health.active_state,
    )
