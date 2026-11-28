"""Research-only four-signal FER3ON +4 consensus strategy."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Any, Sequence

from core.structural_stop import latest_confirmed_m15_stop


STRATEGY_ID = "FER3ON_PLUS4"
STRATEGY_VERSION = "fer3on-plus4-0.1.0"
SOURCE_STRATEGIES = ("SMC", "IMPULSE_RETEST", "TSM", "BOS")
ATR_PERIOD = 14
SWING_LEFT_BARS = 2
SWING_RIGHT_BARS = 2
STOP_BUFFER_ATR = 0.10


@dataclass(frozen=True)
class StrategySignal:
    strategy: str
    signal: str
    entry_price: float
    target_price: float | None = None
    decision_bar_time: str = ""


@dataclass(frozen=True)
class Fer3onPlus4Candidate:
    signal: str
    entry_price: float
    stop_price: float
    target_price: float
    risk_distance: float
    reward_distance: float
    reward_risk: float
    supporting_signals: tuple[str, ...]
    signal_directions: dict[str, str]
    selected_plan_strategy: str
    stop_anchor_price: float
    stop_anchor_time: str | None
    stop_buffer: float
    decision_bar_time: str

    def evidence(self) -> dict[str, Any]:
        return {
            "strategy_id": STRATEGY_ID,
            "strategy_version": STRATEGY_VERSION,
            "timeframe": "M15",
            "consensus_rule": "at_least_two_active_signals_directional_agreement_not_required",
            "supporting_signals": list(self.supporting_signals),
            "signal_directions": dict(self.signal_directions),
            "selected_plan_strategy": self.selected_plan_strategy,
            "entry_price": self.entry_price,
            "stop_price": self.stop_price,
            "stop_anchor_price": self.stop_anchor_price,
            "stop_anchor_time": self.stop_anchor_time,
            "stop_buffer": self.stop_buffer,
            "target_price": self.target_price,
            "risk_distance": self.risk_distance,
            "reward_distance": self.reward_distance,
            "reward_risk": self.reward_risk,
            "decision_bar_time": self.decision_bar_time,
        }


def _value(rate: Any, key: str) -> float:
    try:
        value = float(rate[key])
    except (KeyError, TypeError, IndexError, ValueError):
        value = float(getattr(rate, key))
    if not isfinite(value):
        raise ValueError(f"Candle {key} must be finite")
    return value


def _atr(rates: Sequence[Any]) -> float:
    window = rates[-ATR_PERIOD:]
    ranges: list[float] = []
    for index, candle in enumerate(window):
        high = _value(candle, "high")
        low = _value(candle, "low")
        if high < low:
            raise ValueError("Candle high cannot be below low")
        if index == 0:
            ranges.append(high - low)
        else:
            previous_close = _value(window[index - 1], "close")
            ranges.append(
                max(
                    high - low,
                    abs(high - previous_close),
                    abs(low - previous_close),
                )
            )
    return sum(ranges) / len(ranges) if ranges else 0.0


def build_fer3on_plus4_candidate(
    signals: Sequence[StrategySignal],
    closed_m15_rates: Sequence[Any],
    *,
    min_active_signals: int = 2,
) -> tuple[Fer3onPlus4Candidate | None, str]:
    """Choose the best-RR plan from two or more active signals.

    Opposing signals count toward the threshold. Direction comes from the
    eligible plan with the highest RR after replacing its stop with the latest
    confirmed M15 swing and a small ATR buffer. No absolute stop-distance cap
    is applied.
    """
    if min_active_signals < 2:
        raise ValueError("min_active_signals must be at least two")
    if len(closed_m15_rates) < max(ATR_PERIOD, SWING_LEFT_BARS + SWING_RIGHT_BARS + 1):
        return None, "INSUFFICIENT_CLOSED_M15_HISTORY"

    active: dict[str, StrategySignal] = {}
    for item in signals:
        strategy = str(item.strategy or "").strip().upper()
        direction = str(item.signal or "").strip().upper()
        if strategy not in SOURCE_STRATEGIES:
            raise ValueError(f"Unsupported FER3ON +4 signal source: {strategy!r}")
        if strategy in active:
            raise ValueError(f"Duplicate active signal source: {strategy}")
        if direction not in {"BUY", "SELL"}:
            continue
        if not isfinite(float(item.entry_price)) or item.entry_price <= 0:
            raise ValueError(f"{strategy} entry price must be finite and positive")
        active[strategy] = item

    if len(active) < min_active_signals:
        return None, "FEWER_THAN_TWO_ACTIVE_SIGNALS"

    atr_value = _atr(closed_m15_rates)
    if atr_value <= 0:
        return None, "M15_ATR_UNAVAILABLE"
    directions = {name: item.signal.upper() for name, item in active.items()}
    plans = []
    for priority, strategy in enumerate(SOURCE_STRATEGIES):
        item = active.get(strategy)
        if item is None or item.target_price is None:
            continue
        entry = float(item.entry_price)
        stop_plan = latest_confirmed_m15_stop(
            closed_m15_rates,
            signal=item.signal,
            entry_price=entry,
            atr=atr_value,
        )
        if stop_plan is None:
            continue
        reward_distance = abs(float(item.target_price) - entry)
        risk_distance = abs(entry - stop_plan.stop_price)
        if risk_distance <= 0 or reward_distance <= 0:
            continue
        if item.signal.upper() == "BUY":
            if not stop_plan.stop_price < entry or float(item.target_price) <= entry:
                continue
        elif not float(item.target_price) < entry < stop_plan.stop_price:
            continue
        plans.append(
            (
                reward_distance / risk_distance,
                -priority,
                strategy,
                item,
                stop_plan,
            )
        )

    if not plans:
        return None, "NO_VALID_PLAN_WITH_CONFIRMED_STRUCTURAL_STOP"

    best = max(plans, key=lambda row: (row[0], row[1]))
    reward_risk, _, strategy, selected, stop_plan = best
    direction = selected.signal.upper()
    entry = float(selected.entry_price)
    reward_distance = abs(float(selected.target_price) - entry)
    target = entry + reward_distance if direction == "BUY" else entry - reward_distance
    stop = stop_plan.stop_price
    candidate = Fer3onPlus4Candidate(
        signal=direction,
        entry_price=entry,
        stop_price=stop,
        target_price=target,
        risk_distance=abs(entry - stop),
        reward_distance=reward_distance,
        reward_risk=reward_risk,
        supporting_signals=tuple(name for name in SOURCE_STRATEGIES if name in active),
        signal_directions=directions,
        selected_plan_strategy=strategy,
        stop_anchor_price=stop_plan.anchor_price,
        stop_anchor_time=stop_plan.anchor_time,
        stop_buffer=stop_plan.buffer,
        decision_bar_time=selected.decision_bar_time,
    )
    return candidate, "FER3ON_PLUS4_CONSENSUS_CONFIRMED"
