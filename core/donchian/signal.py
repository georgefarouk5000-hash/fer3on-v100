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


ADX_PERIOD = 14


def _wilder_sum(x: Sequence[float], n: int) -> List[float]:
    out = [float("nan")] * len(x)
    out[n] = sum(x[1:n + 1])
    for i in range(n + 1, len(x)):
        out[i] = out[i - 1] - out[i - 1] / n + x[i]
    return out


def adx_values(rates: Sequence[dict], period: int = ADX_PERIOD) -> List[float]:
    """Wilder ADX per bar (nan until warm-up ends). Same maths as the replay test."""
    n = len(rates)
    nan = float("nan")
    if rates is None or n < 2 * period + 2:
        return [nan] * (n or 0)
    h = [float(r["high"]) for r in rates]
    l = [float(r["low"]) for r in rates]
    c = [float(r["close"]) for r in rates]
    pdm, mdm, tr = [0.0], [0.0], [h[0] - l[0]]
    for i in range(1, n):
        up = h[i] - h[i - 1]
        dn = l[i - 1] - l[i]
        pdm.append(up if (up > dn and up > 0) else 0.0)
        mdm.append(dn if (dn > up and dn > 0) else 0.0)
        tr.append(max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])))
    atr_w, p_w, m_w = _wilder_sum(tr, period), _wilder_sum(pdm, period), _wilder_sum(mdm, period)
    dx = [nan] * n
    for i in range(period, n):
        if atr_w[i] <= 0:
            continue
        pdi, mdi = 100 * p_w[i] / atr_w[i], 100 * m_w[i] / atr_w[i]
        if pdi + mdi > 0:
            dx[i] = 100 * abs(pdi - mdi) / (pdi + mdi)
    adx = [nan] * n
    first = 2 * period - 1
    adx[first] = sum(dx[period:2 * period]) / period
    for i in range(first + 1, n):
        adx[i] = (adx[i - 1] * (period - 1) + dx[i]) / period
    return adx


def d1_adx_rising(d1_rates: Sequence[dict]) -> Optional[bool]:
    """True when ADX(14) of the last CLOSED D1 bar is above the bar before it.

    None when there is not enough D1 history (caller must fail closed).
    """
    if d1_rates is None or len(d1_rates) < 60:
        return None
    adx = adx_values(d1_rates)
    a, b = adx[-1], adx[-2]
    if a != a or b != b:
        return None
    return a > b


def lot_size(balance: float, total_risk_pct: float, n_streams: int, sl_dist: float,
             vol_min: float = 0.01, vol_step: float = 0.01, vol_max: float = 100.0) -> float:
    """Lot for one stream: (balance*risk%/streams) / (SL$ per lot). Floors to step, min lot enforced."""
    if sl_dist <= 0 or balance <= 0 or n_streams <= 0:
        return 0.0
    risk_usd = balance * total_risk_pct / 100.0 / n_streams
    raw = risk_usd / (sl_dist * CONTRACT_OZ_PER_LOT)
    steps = int(raw / vol_step + 1e-9)
    return round(min(vol_max, max(vol_min, steps * vol_step)), 2)
