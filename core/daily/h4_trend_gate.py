"""Optional DAILY trend gate: trade only with the H4 trend (symmetric).

BUY allowed only if the last CLOSED H4 close is above its SMA50; SELL only if below.
Default ON on this local branch (set FER3ON_DAILY_H4_TREND_GATE=False to disable). Rule mirrors the replay-tested gate.
"""
from __future__ import annotations

PERIOD = 50


def _close(bar):
    try:
        return float(bar['close'])
    except (TypeError, KeyError, IndexError, ValueError):
        return float(getattr(bar, 'close'))


def h4_trend_allows(signal, closed_h4_rates, period: int = PERIOD):
    """Return (allowed, reason). Fails open only when history is insufficient."""
    if closed_h4_rates is None or len(closed_h4_rates) < period:
        return True, 'H4_TREND_GATE_INSUFFICIENT_HISTORY'
    closes = [_close(b) for b in closed_h4_rates[-period:]]
    sma = sum(closes) / period
    last = closes[-1]
    side = str(signal).upper()
    if side == 'BUY':
        return (last > sma), 'H4_TREND_UP' if last > sma else 'H4_TREND_GATE_BLOCK_BUY_BELOW_SMA50'
    if side == 'SELL':
        return (last < sma), 'H4_TREND_DOWN' if last < sma else 'H4_TREND_GATE_BLOCK_SELL_ABOVE_SMA50'
    return True, 'H4_TREND_GATE_NO_SIGNAL'
