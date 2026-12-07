"""FastAPI router for Trading Control Plane health and protected commands."""

from __future__ import annotations

import hmac
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field

from backend.config import HUB_API_TOKEN
from backend.orchestrator.engine import OrchestratorEngine
from backend.orchestrator.store import ControlPlaneStore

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


OrchestratorCommandName = Literal[
    "PAUSE_ALL",
    "RESUME_ALL",
    "PAUSE_ENGINE",
    "RESUME_ENGINE",
    "RECONCILE",
    "CIRCUIT_BREAKER",
    "RESOLVE_ANOMALY",
]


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
