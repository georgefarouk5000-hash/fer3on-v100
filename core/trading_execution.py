"""Fail-closed guard for explicitly enabled order submission."""
from __future__ import annotations

from core.mt5_compat import MT5_AVAILABLE, mt5


def trading_execution_status(*, mt5_module=None, mt5_available=None) -> tuple[bool, str]:
    """Return whether order submission is enabled."""
    from core.settings import SHADOW_ONLY_RUNTIME, TRADING_ENABLED

    if not TRADING_ENABLED:
        return False, "TRADING_NOT_ENABLED"
    if SHADOW_ONLY_RUNTIME:
        return False, "SHADOW_ONLY_RUNTIME"

    module = mt5 if mt5_module is None else mt5_module
    available = MT5_AVAILABLE if mt5_available is None else mt5_available
    if not available or module is None:
        return False, "MT5_UNAVAILABLE"

    return True, "ORDERS_ENABLED"
