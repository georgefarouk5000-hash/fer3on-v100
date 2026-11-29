"""Pure Donchian breakout signal + sizing. No MT5 calls, no I/O, no shared state.

Rules (closed bars only, bars oldest -> newest, last element = last CLOSED bar):
  BUY  when close > highest high of the previous N bars
  SELL when close < lowest low of the previous N bars
  SL = SL_ATR * ATR(14), TP = TP_R * SL distance
The module only returns a decision; order placement is done by the caller.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence

ATR_PERIOD = 14
SL_ATR = 2.0
TP_R = 3.0
CONTRACT_OZ_PER_LOT = 100.0

# (timeframe, channel length). One open position per stream at a time.
DEFAULT_STREAMS = (
    ("H1", 10), ("H1", 20), ("H1", 40),
    ("H4", 10), ("H4", 20), ("H4", 40),
    ("D1", 10), ("D1", 20),
)


def atr(rates: Sequence[dict], period: int = ATR_PERIOD) -> Optional[float]:
    """Wilder-style EMA (alpha=1/period) of true range over the supplied bars."""
    if rates is None or len(rates) < period + 1:
        return None
    a = None
    alpha = 1.0 / period
    for i in range(1, len(rates)):
        pc = rates[i - 1]["close"]
        tr = max(rates[i]["high"] - rates[i]["low"],
                 abs(rates[i]["high"] - pc), abs(rates[i]["low"] - pc))
        a = tr if a is None else a + alpha * (tr - a)
    return a


def donchian_signal(rates: Sequence[dict], channel: int,
                    sl_atr: float = SL_ATR, tp_r: float = TP_R) -> Optional[Dict]:
    """Return {'direction','sl_dist','tp_dist','channel_high','channel_low'} or None."""
    if rates is None or len(rates) < max(channel, ATR_PERIOD) + 2:
        return None
    last = rates[-1]
    prev = rates[-1 - channel:-1]
    hi = max(b["high"] for b in prev)
    lo = min(b["low"] for b in prev)
    a = atr(rates)
    if not a or a <= 0:
        return None
    if last["close"] > hi:
        direction = "BUY"
    elif last["close"] < lo:
        direction = "SELL"
    else:
        return None
    sl = sl_atr * a
    return {"direction": direction, "sl_dist": sl, "tp_dist": tp_r * sl,
            "channel_high": hi, "channel_low": lo}


def lot_size(balance: float, total_risk_pct: float, n_streams: int, sl_dist: float,
             vol_min: float = 0.01, vol_step: float = 0.01, vol_max: float = 100.0) -> float:
    """Lot for one stream: (balance*risk%/streams) / (SL$ per lot). Floors to step, min lot enforced."""
    if sl_dist <= 0 or balance <= 0 or n_streams <= 0:
        return 0.0
    risk_usd = balance * total_risk_pct / 100.0 / n_streams
    raw = risk_usd / (sl_dist * CONTRACT_OZ_PER_LOT)
    steps = int(raw / vol_step + 1e-9)
    return round(min(vol_max, max(vol_min, steps * vol_step)), 2)
