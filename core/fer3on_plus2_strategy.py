"""Fer3on Plus 2: IMPULSE_RETEST signals, only in the 2 days after a D1 inside bar.

Separate strategy. It calls build_impulse_retest_candidate read-only and never
changes IMPULSE_RETEST. The D1 candle is built here from closed M15 bars with a
day start of 22:00 UTC (not the MT5 native D1).
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Sequence

from core.impulse_retest_strategy import (
    ImpulseRetestCandidate,
    build_impulse_retest_candidate,
)
from core.structural_stop import latest_confirmed_m15_stop

STRATEGY_ID = "FER3ON_PLUS2"
STRATEGY_VERSION = "fer3on-plus2-1.0.0"
WINDOW_DAYS = 2
DAY_START_UTC_HOUR = 22
DAY_SECONDS = 86400
M15_SECONDS = 900
# Closed M15 bars needed to rebuild enough D1 candles (about 8 trading days).
M15_HISTORY_BARS = 1000


def _v(rate: Any, key: str) -> float:
    try:
        return float(rate[key])
    except (KeyError, TypeError, IndexError, ValueError):
        return float(getattr(rate, key))


def aggregate_d1(
    m15_utc: Sequence[Any],
    *,
    day_start_hour: int = DAY_START_UTC_HOUR,
) -> list[dict]:
    """Build D1 candles from M15 bars whose 'time' is UTC epoch seconds.

    The first group is dropped because the history may start mid-day.
    """
    shift = (24 - day_start_hour) * 3600
    days: list[dict] = []
    key = None
    for bar in m15_utc:
        t = int(_v(bar, "time"))
        k = (t + shift) // DAY_SECONDS
        if k != key:
            key = k
            days.append(
                {
                    "time": k * DAY_SECONDS - shift,
                    "open": _v(bar, "open"),
                    "high": _v(bar, "high"),
                    "low": _v(bar, "low"),
                    "close": _v(bar, "close"),
                }
            )
        else:
            d = days[-1]
            d["high"] = max(d["high"], _v(bar, "high"))
            d["low"] = min(d["low"], _v(bar, "low"))
            d["close"] = _v(bar, "close")
    return days[1:]


def is_inside_bar(day: dict, prior: dict) -> bool:
    """Strict-as-tested inside day: high <= prior high and low >= prior low."""
    return day["high"] <= prior["high"] and day["low"] >= prior["low"]


def window_state(d1_closed: Sequence[dict], now_utc: int) -> tuple[bool, str]:
    """Return (active, reason). d1_closed holds only fully closed D1 candles."""
    n = len(d1_closed)
    if n < 3:
        return False, "NOT_ENOUGH_D1_HISTORY"
    j = n - 1
    for k in range(1, WINDOW_DAYS + 1):
        m = j - k + 1
        if m < 1:
            break
        if is_inside_bar(d1_closed[m], d1_closed[m - 1]):
            inside_end = d1_closed[m]["time"] + DAY_SECONDS
            # calendar guard: weekends must not stretch the 2-day window
            if now_utc - inside_end < DAY_SECONDS * k:
                return True, f"INSIDE_BAR_WINDOW_DAY_{k}"
            return False, "WINDOW_EXPIRED_CALENDAR"
    return False, "NO_RECENT_D1_INSIDE_BAR"


def closed_d1(m15_utc: Sequence[Any], now_utc: int) -> list[dict]:
    """D1 candles whose day has fully ended at now_utc."""
    return [d for d in aggregate_d1(m15_utc) if d["time"] + DAY_SECONDS <= now_utc]


def build_plus2_candidate(
    m15_utc_long: Sequence[Any],
    m15_rates: Sequence[Any],
    *,
    now_utc: int,
    buy_entry: float,
    sell_entry: float,
    atr: float,
) -> tuple[ImpulseRetestCandidate | None, str]:
    """IMPULSE_RETEST candidate, gated by the D1 inside-bar window.

    m15_utc_long: closed M15 bars with UTC epoch times (D1 rebuild).
    m15_rates: closed M15 bars passed to the IMPULSE builder and stop logic.
    now_utc: UTC time at which the last M15 bar closed.
    """
    active, reason = window_state(closed_d1(m15_utc_long, now_utc), now_utc)
    if not active:
        return None, reason
    candidate, why = build_impulse_retest_candidate(
        m15_rates, buy_entry=buy_entry, sell_entry=sell_entry
    )
    if candidate is None:
        return None, why
    stop_plan = latest_confirmed_m15_stop(
        m15_rates,
        signal=candidate.signal,
        entry_price=candidate.entry_price,
        atr=float(atr or 0.0),
    )
    if stop_plan is None:
        return None, "NO_CONFIRMED_M15_STRUCTURAL_STOP"
    entry = candidate.entry_price
    target = candidate.target_price
    risk = abs(entry - stop_plan.stop_price)
    if risk <= 0 or abs(target - entry) <= 0:
        return None, "INVALID_STOP_GEOMETRY"
    if candidate.signal == "BUY" and not (stop_plan.stop_price < entry < target):
        return None, "INVALID_STOP_GEOMETRY"
    if candidate.signal == "SELL" and not (target < entry < stop_plan.stop_price):
        return None, "INVALID_STOP_GEOMETRY"
    # Target stays exactly as IMPULSE_RETEST built it (as tested in the replay);
    # only the stop is replaced by the confirmed M15 swing stop.
    return (
        replace(
            candidate,
            stop_price=stop_plan.stop_price,
            risk_distance=risk,
            reward_distance=abs(target - entry),
            stop_anchor_time=stop_plan.anchor_time or candidate.impulse_bar_time,
            stop_anchor_price=stop_plan.anchor_price,
        ),
        reason,
    )
