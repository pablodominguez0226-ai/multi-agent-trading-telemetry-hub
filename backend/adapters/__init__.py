"""Bot telemetry adapters package."""

from backend.adapters.btc import collect_btc_snapshot
from backend.adapters.deriv import collect_deriv_snapshot
from backend.adapters.oro import collect_oro_snapshot

__all__ = ["collect_oro_snapshot", "collect_btc_snapshot", "collect_deriv_snapshot"]
