"""FastAPI entrypoint serving telemetry WebSocket, admin controls, and React build."""

from __future__ import annotations

import asyncio
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.collector import collect_hub_snapshot
from backend.config import FRONTEND_DIST_DIR, HUB_HOST, HUB_PORT, WS_PUSH_INTERVAL_SEC
from backend.control import router as control_router
from backend.models import HubSnapshot
from backend.orchestrator.config import ORCHESTRATOR_SERVICE_NAME
from backend.orchestrator.routes import orchestrator_engine, router as orchestrator_router


class TelemetryHubState:
    """In-memory snapshot cache and WebSocket broadcast loop."""

    def __init__(self) -> None:
        self.latest_snapshot: HubSnapshot | None = None
        self.clients: set[WebSocket] = set()
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        self.latest_snapshot = await collect_hub_snapshot()
        self._task = asyncio.create_task(self._poll_loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _poll_loop(self) -> None:
        while True:
            try:
                snapshot = await collect_hub_snapshot()
                self.latest_snapshot = snapshot
                if self.clients:
                    payload = snapshot.model_dump_json()
                    dead: list[WebSocket] = []
                    for ws in list(self.clients):
                        try:
                            await ws.send_text(payload)
                        except Exception:
                            dead.append(ws)
                    for ws in dead:
                        self.clients.discard(ws)
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
            await asyncio.sleep(WS_PUSH_INTERVAL_SEC)


hub_state = TelemetryHubState()


async def _is_orchestrator_service_active() -> bool:
    try:
        proc = await asyncio.create_subprocess_exec(
            "systemctl",
            "is-active",
            "--quiet",
            ORCHESTRATOR_SERVICE_NAME,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await asyncio.wait_for(proc.communicate(), timeout=1.5)
        return proc.returncode == 0
    except Exception:
        return False


@asynccontextmanager
async def lifespan(_app: FastAPI):
    embedded_cfg = os.getenv("ORCHESTRATOR_EMBEDDED", "auto").strip().lower()
    should_run_embedded = embedded_cfg == "true" or (
        embedded_cfg != "false" and not await _is_orchestrator_service_active()
    )
    if should_run_embedded:
        orchestrator_engine.start(start_telegram=True)
    await hub_state.start()
    try:
        yield
    finally:
        await hub_state.stop()
        if should_run_embedded:
            await orchestrator_engine.stop()


app = FastAPI(title="Trading Hub 3D", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(control_router)
app.include_router(orchestrator_router)


@app.get("/api/health")
async def api_health() -> dict:
    snap = hub_state.latest_snapshot
    return {
        "status": "ok",
        "service": "trading-hub-3d",
        "timestamp": time.time(),
        "clients": len(hub_state.clients),
        "bots": {
            bid: {
                "node_state": b.node_state,
                "active_state": b.status.active_state,
                "degraded_reason": b.degraded_reason,
            }
            for bid, b in (snap.bots.items() if snap else {})
        },
        "frontend_ready": (FRONTEND_DIST_DIR / "index.html").is_file(),
    }


@app.get("/api/snapshot", response_model=HubSnapshot)
async def api_snapshot() -> HubSnapshot:
    if hub_state.latest_snapshot is None:
        hub_state.latest_snapshot = await collect_hub_snapshot()
    return hub_state.latest_snapshot


@app.websocket("/ws/telemetry")
async def ws_telemetry(websocket: WebSocket) -> None:
    await websocket.accept()
    hub_state.clients.add(websocket)
    try:
        if hub_state.latest_snapshot is not None:
            await websocket.send_text(hub_state.latest_snapshot.model_dump_json())
        while True:
            # Keep socket alive and allow optional client ping
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        hub_state.clients.discard(websocket)


# Serve static Vite assets if frontend/dist exists
assets_dir = FRONTEND_DIST_DIR / "assets"
if assets_dir.is_dir():
    app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")


@app.get("/")
async def serve_root():
    index_file = FRONTEND_DIST_DIR / "index.html"
    if not index_file.is_file():
        raise HTTPException(status_code=503, detail="Frontend build not found in frontend/dist")
    return FileResponse(index_file)


@app.get("/{full_path:path}")
async def serve_spa(full_path: str):
    if full_path.startswith("api/") or full_path.startswith("ws/"):
        raise HTTPException(status_code=404, detail="Endpoint not found")
    candidate = (FRONTEND_DIST_DIR / full_path).resolve()
    if FRONTEND_DIST_DIR.exists() and str(candidate).startswith(str(FRONTEND_DIST_DIR.resolve())) and candidate.is_file():
        return FileResponse(candidate)
    index_file = FRONTEND_DIST_DIR / "index.html"
    if index_file.is_file():
        return FileResponse(index_file)
    raise HTTPException(status_code=404, detail="Frontend build not found")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("backend.main:app", host=HUB_HOST, port=HUB_PORT, ws_ping_interval=20, ws_ping_timeout=20)
