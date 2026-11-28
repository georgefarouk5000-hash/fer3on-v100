"""Canonical account-relative loss limits shared by risk and execution gates."""

import math
from typing import Optional

from core.settings import (
    MAX_DAILY_LOSS_PERCENT,
    MAX_TRADE_RISK_PERCENT,
    MAX_TOTAL_OPEN_RISK_PERCENT,
)


def _positive_finite(value: float, name: str) -> float:
    result = float(value)
    if not math.isfinite(result) or result <= 0:
        raise ValueError(f"{name} must be a positive finite number")
    return result


def daily_loss_limit_usd(balance: float) -> float:
    """Return the daily loss ceiling for the supplied live account balance."""
    return _positive_finite(balance, "balance") * MAX_DAILY_LOSS_PERCENT / 100.0


def trade_risk_limit_usd(balance: float) -> float:
    """Return the maximum planned stop-loss amount for one trade."""
    return _positive_finite(balance, "balance") * MAX_TRADE_RISK_PERCENT / 100.0


def total_open_risk_limit_usd(day_start_balance: float) -> float:
    """Return the account's total open-risk budget for the UTC trading day."""
    return (
        _positive_finite(day_start_balance, "day_start_balance")
        * MAX_TOTAL_OPEN_RISK_PERCENT
        / 100.0
    )


def max_lot_for_trade_risk(
    *,
    balance: float,
    stop_distance: float,
    tick_value: float,
    tick_size: float,
    volume_step: float,
    risk_budget_usd: Optional[float] = None,
) -> float:
    """Floor the volume to both the per-trade cap and optional risk budget."""
    stop = _positive_finite(stop_distance, "stop_distance")
    value = _positive_finite(tick_value, "tick_value")
    size = _positive_finite(tick_size, "tick_size")
    step = _positive_finite(volume_step, "volume_step")
    risk_per_lot = stop / size * value
    risk_limit = trade_risk_limit_usd(balance)
    if risk_budget_usd is not None:
        budget = float(risk_budget_usd)
        if not math.isfinite(budget):
            raise ValueError("risk_budget_usd must be finite")
        risk_limit = min(risk_limit, max(0.0, budget))
    lot = risk_limit / risk_per_lot
    return round(math.floor((lot + 1e-12) / step) * step, 8)
