"""Closed-candle IMPULSE_RETEST signal rules ported from FER3ON Next."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Sequence

from core.structural_stop import latest_confirmed_m15_stop


STRATEGY_ID = "IMPULSE_RETEST"
STRATEGY_VERSION = "impulse-retest-0.2.0"
ATR_PERIOD = 14
MIN_IMPULSE_BODY_ATR = 1.50
MAX_IMPULSE_AGE_BARS = 8
MIN_CONFIRMATION_BODY_ATR = 0.20
STOP_BUFFER_ATR = 0.15
MIN_REWARD_RISK = 1.20
TARGET_RR = 2.50


def apply_m15_structural_stop(
    candidate: "ImpulseRetestCandidate",
    closed_rates: Sequence[Any],
) -> tuple["ImpulseRetestCandidate | None", str]:
    """Replace the impulse stop with the latest confirmed M15 pivot."""
    atr_value = candidate.atr_at_impulse
    stop_plan = latest_confirmed_m15_stop(
        closed_rates,
        signal=candidate.signal,
        entry_price=candidate.entry_price,
        atr=atr_value,
        buffer_atr=STOP_BUFFER_ATR,
    )
    if stop_plan is None:
        return None, "NO_CONFIRMED_M15_STRUCTURAL_STOP"

    risk_distance = abs(candidate.entry_price - stop_plan.stop_price)
    if risk_distance <= 0:
        return None, "INVALID_STOP_GEOMETRY"

    target = (
        candidate.entry_price + candidate.reward_risk * risk_distance
        if candidate.signal == "BUY"
        else candidate.entry_price - candidate.reward_risk * risk_distance
    )
    return (
        replace(
            candidate,
            stop_price=stop_plan.stop_price,
            target_price=target,
            risk_distance=risk_distance,
            reward_distance=abs(target - candidate.entry_price),
            stop_anchor_time=stop_plan.anchor_time or candidate.impulse_bar_time,
            stop_anchor_price=stop_plan.anchor_price,
        ),
        "M15_STRUCTURAL_STOP_TARGET_CONFIRMED",
    )


@dataclass(frozen=True)
class ImpulseRetestCandidate:
    signal: str
    decision_bar_time: str
    entry_price: float
    stop_price: float
    target_price: float
    risk_distance: float
    reward_distance: float
    reward_risk: float
    atr_at_impulse: float
    impulse_bar_time: str
    impulse_open: float
    impulse_high: float
    impulse_low: float
    impulse_close: float
    impulse_body_atr: float
    midpoint: float
    age_bars: int
    stop_anchor_time: str = ""
    stop_anchor_price: float = 0.0

    @property
    def entry_conditions(self) -> list[str]:
        return [
            f"IMPULSE_BODY_AT_LEAST_{MIN_IMPULSE_BODY_ATR:.2f}_ATR",
            "MIDPOINT_RETEST_ON_CLOSED_CANDLE",
            "CONTINUATION_CLOSE_CONFIRMED",
            f"CONFIRMATION_BODY_AT_LEAST_{MIN_CONFIRMATION_BODY_ATR:.2f}_ATR",
            f"PLANNED_RR_AT_LEAST_{MIN_REWARD_RISK:.2f}",
        ]

    @property
    def entry_reason(self) -> str:
        return f"{STRATEGY_ID}: " + " + ".join(self.entry_conditions)

    def evidence(self) -> dict[str, Any]:
        return {
            "strategy_version": STRATEGY_VERSION,
            "timeframe": "M15",
            "impulse_bar_time": self.impulse_bar_time,
            "decision_bar_time": self.decision_bar_time,
            "impulse_body_atr": self.impulse_body_atr,
            "atr_at_impulse": self.atr_at_impulse,
            "impulse_direction": self.signal,
            "midpoint": self.midpoint,
            "age_bars": self.age_bars,
            "entry_price": self.entry_price,
            "stop_price": self.stop_price,
            "stop_anchor_time": self.stop_anchor_time,
            "stop_anchor_price": self.stop_anchor_price,
            "target_price": self.target_price,
            "risk_distance": self.risk_distance,
            "reward_distance": self.reward_distance,
            "planned_rr": self.reward_risk,
        }


def _value(rate: Any, key: str) -> float:
    try:
        return float(rate[key])
    except (KeyError, TypeError, IndexError, ValueError):
        return float(getattr(rate, key))


def _time(rate: Any) -> str:
    try:
        raw = rate["time"]
    except (KeyError, TypeError, IndexError, ValueError):
        raw = getattr(rate, "time")
    if isinstance(raw, datetime):
        value = raw
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    return datetime.fromtimestamp(float(raw), timezone.utc).isoformat()


def _atr_before(rates: Sequence[Any], index: int) -> float:
    start = max(0, index - ATR_PERIOD)
    window = rates[start:index]
    if len(window) == 0:
        return 0.0
    true_ranges = []
    for offset, rate in enumerate(window):
        high = _value(rate, "high")
        low = _value(rate, "low")
        if offset == 0:
            true_ranges.append(high - low)
            continue
        previous_close = _value(window[offset - 1], "close")
        true_ranges.append(
            max(
                high - low,
                abs(high - previous_close),
                abs(low - previous_close),
            )
        )
    return sum(true_ranges) / len(true_ranges)


def build_impulse_retest_candidate(
    closed_rates: Sequence[Any],
    *,
    buy_entry: float,
    sell_entry: float,
) -> tuple[ImpulseRetestCandidate | None, str]:
    """Evaluate the latest closed M15 candle without using a forming candle."""
    if len(closed_rates) < ATR_PERIOD + 4:
        return None, "INSUFFICIENT_CLOSED_M15_BARS"
    if buy_entry <= 0 or sell_entry <= 0:
        raise ValueError("Both executable quote prices must be positive")

    last_index = len(closed_rates) - 1
    first_impulse_index = max(
        ATR_PERIOD,
        len(closed_rates) - MAX_IMPULSE_AGE_BARS - 2,
    )
    impulse_index = None
    impulse_atr = 0.0
    impulse_direction = 0
    for index in range(last_index - 2, first_impulse_index - 1, -1):
        atr_value = _atr_before(closed_rates, index)
        candle_open = _value(closed_rates[index], "open")
        candle_close = _value(closed_rates[index], "close")
        body = abs(candle_close - candle_open)
        direction = 1 if candle_close > candle_open else -1 if candle_close < candle_open else 0
        if atr_value > 0 and direction and body >= MIN_IMPULSE_BODY_ATR * atr_value:
            impulse_index = index
            impulse_atr = atr_value
            impulse_direction = direction
            break
    if impulse_index is None:
        return None, "NO_RECENT_QUALIFIED_IMPULSE"

    impulse = closed_rates[impulse_index]
    confirmation = closed_rates[last_index]
    age = last_index - impulse_index
    impulse_open = _value(impulse, "open")
    impulse_high = _value(impulse, "high")
    impulse_low = _value(impulse, "low")
    impulse_close = _value(impulse, "close")
    midpoint = (impulse_high + impulse_low) / 2.0
    confirmation_open = _value(confirmation, "open")
    confirmation_high = _value(confirmation, "high")
    confirmation_low = _value(confirmation, "low")
    confirmation_close = _value(confirmation, "close")
    confirmation_body = abs(confirmation_close - confirmation_open)

    if age < 1 or age > MAX_IMPULSE_AGE_BARS:
        return None, "IMPULSE_RETEST_EXPIRED"
    if impulse_direction > 0:
        confirmed = (
            confirmation_low <= midpoint
            and confirmation_close > midpoint
            and confirmation_close > confirmation_open
            and confirmation_body >= MIN_CONFIRMATION_BODY_ATR * impulse_atr
        )
        signal = "BUY"
        entry = buy_entry
        stop = impulse_low - STOP_BUFFER_ATR * impulse_atr
    else:
        confirmed = (
            confirmation_high >= midpoint
            and confirmation_close < midpoint
            and confirmation_close < confirmation_open
            and confirmation_body >= MIN_CONFIRMATION_BODY_ATR * impulse_atr
        )
        signal = "SELL"
        entry = sell_entry
        stop = impulse_high + STOP_BUFFER_ATR * impulse_atr
    if not confirmed:
        return None, "WAITING_FOR_MIDPOINT_RETEST_CONFIRMATION"

    risk = abs(entry - stop)
    if risk <= 0:
        return None, "INVALID_STOP_GEOMETRY"
    target = (
        max(impulse_high, entry + TARGET_RR * risk)
        if signal == "BUY"
        else min(impulse_low, entry - TARGET_RR * risk)
    )
    reward = abs(target - entry)
    reward_risk = reward / risk
    if reward_risk < MIN_REWARD_RISK:
        return None, "IMPULSE_RETEST_RR_TOO_LOW"

    return (
        ImpulseRetestCandidate(
            signal=signal,
            decision_bar_time=_time(confirmation),
            entry_price=entry,
            stop_price=stop,
            target_price=target,
            risk_distance=risk,
            reward_distance=reward,
            reward_risk=reward_risk,
            atr_at_impulse=impulse_atr,
            impulse_bar_time=_time(impulse),
            impulse_open=impulse_open,
            impulse_high=impulse_high,
            impulse_low=impulse_low,
            impulse_close=impulse_close,
            impulse_body_atr=abs(impulse_close - impulse_open) / impulse_atr,
            midpoint=midpoint,
            age_bars=age,
        ),
        "IMPULSE_MIDPOINT_RETEST_CONTINUATION_CONFIRMED",
    )
