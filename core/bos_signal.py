"""Closed-candle BOS signal generation used by FER3ON +4."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Sequence

from core.choch_engine import detect_real_bos
from core.structural_stop import latest_confirmed_m15_stop


SIGNAL_SOURCE = "BOS"
SIGNAL_VERSION = "bos-source-0.1.0"
ATR_PERIOD = 14
LOOKBACK_BARS = 20
TARGET_RR = 2.0


@dataclass(frozen=True)
class BOSSignal:
    signal: str
    decision_bar_time: str
    entry_price: float
    stop_price: float
    target_price: float
    risk_distance: float
    reward_distance: float
    reward_risk: float
    bos_level: float
    stop_anchor_time: str | None
    stop_anchor_price: float
    stop_buffer: float

    @property
    def entry_reason(self) -> str:
        return "BOS: CLOSED_M15_STRUCTURE_BREAK"

    @property
    def entry_conditions(self) -> list[str]:
        return [
            "CLOSED_M15_STRUCTURE_BREAK",
            "LATEST_CONFIRMED_M15_STRUCTURAL_STOP",
            f"TARGET_RR_{TARGET_RR:.1f}",
        ]

    def evidence(self) -> dict[str, Any]:
        return {
            "signal_source": SIGNAL_SOURCE,
            "signal_version": SIGNAL_VERSION,
            "timeframe": "M15",
            "decision_bar_time": self.decision_bar_time,
            "signal": self.signal,
            "bos_level": self.bos_level,
            "entry_price": self.entry_price,
            "stop_price": self.stop_price,
            "stop_anchor_time": self.stop_anchor_time,
            "stop_anchor_price": self.stop_anchor_price,
            "stop_buffer": self.stop_buffer,
            "target_price": self.target_price,
            "risk_distance": self.risk_distance,
            "reward_risk": self.reward_risk,
        }


def _value(rate: Any, key: str) -> float:
    try:
        return float(rate[key])
    except (KeyError, TypeError, IndexError, ValueError):
        return float(getattr(rate, key))


def _bar_time(rate: Any) -> str:
    try:
        raw = rate["time"]
    except (KeyError, TypeError, IndexError, ValueError):
        raw = getattr(rate, "time")
    if isinstance(raw, datetime):
        value = raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    return datetime.fromtimestamp(float(raw), timezone.utc).isoformat()


def _atr(rates: Sequence[Any]) -> float:
    window = rates[-ATR_PERIOD:]
    true_ranges: list[float] = []
    for index, candle in enumerate(window):
        high = _value(candle, "high")
        low = _value(candle, "low")
        if high < low:
            raise ValueError("Candle high cannot be below low")
        if index == 0:
            true_ranges.append(high - low)
        else:
            previous_close = _value(window[index - 1], "close")
            true_ranges.append(
                max(
                    high - low,
                    abs(high - previous_close),
                    abs(low - previous_close),
                )
            )
    return sum(true_ranges) / len(true_ranges) if true_ranges else 0.0


def build_bos_signal(
    closed_m15_rates: Sequence[Any],
    *,
    buy_entry: float,
    sell_entry: float,
) -> tuple[BOSSignal | None, str]:
    """Build a BOS source signal and target plan after a confirmed M15 close."""
    if len(closed_m15_rates) < max(LOOKBACK_BARS, ATR_PERIOD):
        return None, "INSUFFICIENT_CLOSED_M15_HISTORY"
    if buy_entry <= 0 or sell_entry <= 0:
        raise ValueError("Both executable quote prices must be positive")

    bos_type, bos_level, confirmed = detect_real_bos(
        closed_m15_rates,
        lookback=LOOKBACK_BARS,
        verbose=False,
    )
    if not confirmed:
        return None, "NO_CONFIRMED_M15_BOS"

    signal = "BUY" if bos_type == "BOS_UP" else "SELL"
    entry = float(buy_entry if signal == "BUY" else sell_entry)
    atr_value = _atr(closed_m15_rates)
    if atr_value <= 0:
        return None, "M15_ATR_UNAVAILABLE"
    stop_plan = latest_confirmed_m15_stop(
        closed_m15_rates,
        signal=signal,
        entry_price=entry,
        atr=atr_value,
    )
    if stop_plan is None:
        return None, "NO_CONFIRMED_M15_STRUCTURAL_STOP"

    risk_distance = abs(entry - stop_plan.stop_price)
    if risk_distance <= 0:
        return None, "INVALID_STOP_GEOMETRY"
    reward_distance = TARGET_RR * risk_distance
    target = entry + reward_distance if signal == "BUY" else entry - reward_distance
    decision_bar_time = _bar_time(closed_m15_rates[-1])
    return (
        BOSSignal(
            signal=signal,
            decision_bar_time=decision_bar_time,
            entry_price=entry,
            stop_price=stop_plan.stop_price,
            target_price=target,
            risk_distance=risk_distance,
            reward_distance=reward_distance,
            reward_risk=TARGET_RR,
            bos_level=float(bos_level),
            stop_anchor_time=stop_plan.anchor_time,
            stop_anchor_price=stop_plan.anchor_price,
            stop_buffer=stop_plan.buffer,
        ),
        "BOS_CLOSED_BAR_CONFIRMED",
    )
