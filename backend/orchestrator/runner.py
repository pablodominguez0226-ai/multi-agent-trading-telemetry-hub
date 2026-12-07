"""Standalone runner for deploy/trading-orchestrator.service."""

from __future__ import annotations

import asyncio
import logging
import signal

from backend.orchestrator.engine import OrchestratorEngine
from backend.orchestrator.store import ControlPlaneStore

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("orchestrator.runner")


async def _main() -> None:
    store = ControlPlaneStore()
    engine = OrchestratorEngine(store=store)
    stop_event = asyncio.Event()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop_event.set)

    engine.start(start_telegram=True)
    logger.info("trading-orchestrator runner active (telegram=%s)", engine.telegram.mode)
    try:
        await stop_event.wait()
    finally:
        logger.info("Shutting down trading-orchestrator...")
        await engine.stop()


def main() -> None:
    asyncio.run(_main())


if __name__ == "__main__":
    main()
