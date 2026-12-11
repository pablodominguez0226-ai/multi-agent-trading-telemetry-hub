"""FastAPI router for Trading Control Plane health and protected commands."""

from __future__ import annotations

import hmac
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field

from backend.config import HUB_API_TOKEN
from backend.orchestrator.engine import OrchestratorEngine
from backend.orchestrator.store import ControlPlaneStore
from sdk.control_client import normalize_engine_name

router = APIRouter(prefix="/api/orchestrator", tags=["orchestrator"])

_store = ControlPlaneStore()
orchestrator_engine = OrchestratorEngine(store=_store)


def get_orchestrator_store() -> ControlPlaneStore:
    return _store


def verify_orchestrator_token(
    x_api_token: str | None = Header(default=None, alias="X-API-Token"),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> None:
    """Accept either X-API-Token or Authorization: Bearer <HUB_API_TOKEN>."""
    candidate = (x_api_token or "").strip()
    if not candidate and authorization:
        parts = authorization.strip().split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            candidate = parts[1].strip()
    if not candidate or not hmac.compare_digest(candidate, HUB_API_TOKEN):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Token / Bearer token",
        )


def verify_orchestrator_token_or_local(
    request: Request,
    x_api_token: str | None = Header(default=None, alias="X-API-Token"),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> None:
    """Allow local loopbacks (127.0.0.1 / ::1) from co-located engines or valid API token."""
    client_host = request.client.host if request.client else ""
    if client_host in {"127.0.0.1", "::1", "localhost"}:
        return
    verify_orchestrator_token(x_api_token=x_api_token, authorization=authorization)


OrchestratorCommandName = Literal[
    "PAUSE_ALL",
    "RESUME_ALL",
    "PAUSE_ENGINE",
    "RESUME_ENGINE",
    "RECONCILE",
    "CIRCUIT_BREAKER",
    "RESOLVE_ANOMALY",
]


class OrchestratorEventRequest(BaseModel):
    engine: str
    code: str
    severity: Literal["INFO", "WARN", "CRITICAL"] = "WARN"
    title: str = ""
    root_cause: str = ""
    suggested_action: str = ""
    fingerprint: str | None = None


class OrchestratorCommandRequest(BaseModel):
    command: OrchestratorCommandName
    engine: str | None = None
    target_engine: str | None = None
    fingerprint: str | None = None
    anomaly_id: int | None = None
    reason: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


@router.get("/health")
async def orchestrator_health() -> dict[str, Any]:
    """Return consolidated control_plane, heartbeats, aggregated_risk, active_anomalies, and commands."""
    return _store.get_health_payload()


@router.post("/command", dependencies=[Depends(verify_orchestrator_token)])
async def orchestrator_command(body: OrchestratorCommandRequest) -> dict[str, Any]:
    """Execute a protected orchestrator governance command."""
    merged_payload = dict(body.payload)
    if body.fingerprint is not None:
        merged_payload.setdefault("fingerprint", body.fingerprint)
    if body.anomaly_id is not None:
        merged_payload.setdefault("anomaly_id", body.anomaly_id)
    if body.reason is not None:
        merged_payload.setdefault("reason", body.reason)

    target = body.target_engine or body.engine
    result = await orchestrator_engine.execute_command(
        body.command,
        target_engine=target,
        issued_by="api",
        payload=merged_payload,
    )
    if not result.get("ok"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT
            if "KILL_SWITCH" in str(result.get("message", ""))
            else status.HTTP_400_BAD_REQUEST,
            detail=result.get("message", "Command rejected"),
        )
    return {
        **result,
        "state": _store.get_health_payload(),
    }


_SILENT_WHEN_PAUSED_CODES = {"MT5_OFFLINE", "MT5_BRIDGE_OFFLINE", "FEED_STALE", "MT5_LATENCY_HIGH"}


@router.post("/events", dependencies=[Depends(verify_orchestrator_token_or_local)])
@router.post("/anomalies", dependencies=[Depends(verify_orchestrator_token_or_local)])
async def orchestrator_ingest_event(body: OrchestratorEventRequest) -> dict[str, Any]:
    """Ingest technical errors/anomalies from operational engines and centralize alerting."""
    raw_eng = body.engine.strip().lower()
    if raw_eng in {"all", "bridge"}:
        norm_eng = raw_eng
    else:
        try:
            norm_eng = normalize_engine_name(raw_eng)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    code = body.code.strip().upper()
    cp = _store.get_control_plane()
    global_state = str(cp.get("global_state") or "RUNNING").upper()
    eng_paused = (
        global_state == "PAUSED"
        or (norm_eng in {"btc", "gold", "deriv"} and not bool(cp.get(f"{norm_eng}_enabled")))
    )
    if code in _SILENT_WHEN_PAUSED_CODES and eng_paused:
        return {
            "ok": True,
            "suppressed": True,
            "reason": "Engine/Global state is PAUSED",
        }

    fp = (body.fingerprint or f"BOT_EVENT:{code}:{norm_eng}").strip()
    embedded_active = bool(getattr(orchestrator_engine, "_running", False))
    anom, event_type = _store.upsert_anomaly(
        fingerprint=fp,
        engine=norm_eng,
        severity=body.severity,
        code=code,
        title=body.title or f"{code} en {norm_eng.upper()}",
        root_cause=body.root_cause or body.title or code,
        suggested_action=body.suggested_action or "Revisar logs del servicio afectado y ejecutar /fix si persiste.",
        source="bot_event",
        pending_notify=not embedded_active,
    )
    if embedded_active and event_type in {"NEW", "ESCALATED"}:
        await orchestrator_engine.telegram.notify_anomaly_event(anom, event_type)
    return {
        "ok": True,
        "suppressed": False,
        "event_type": event_type,
        "anomaly": anom,
    }
