"""Confirmed M15 swing-stop selection shared by live and research strategies."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from math import isfinite
from typing import Any, Sequence


SWING_LEFT_BARS = 2
SWING_RIGHT_BARS = 2
DEFAULT_STOP_BUFFER_ATR = 0.10


@dataclass(frozen=True)
class StructuralStop:
    signal: str
    anchor_price: float
    anchor_time: str | None
    stop_price: float
    buffer: float
    selection_reason: str


def _value(rate: Any, key: str) -> float:
    try:
        value = float(rate[key])
    except (KeyError, TypeError, IndexError, ValueError):
        value = float(getattr(rate, key))
    if not isfinite(value):
        raise ValueError(f"Candle {key} must be finite")
    return value


def _time(rate: Any) -> str | None:
    try:
        raw = rate["time"]
    except (KeyError, TypeError, IndexError, ValueError, AttributeError):
        raw = getattr(rate, "time", None)
    if raw is None:
        return None
    if isinstance(raw, datetime):
        value = raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    try:
        return datetime.fromtimestamp(float(raw), timezone.utc).isoformat()
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def latest_confirmed_m15_stop(
    closed_rates: Sequence[Any],
    *,
    signal: str,
    entry_price: float,
    atr: float,
    buffer_atr: float = DEFAULT_STOP_BUFFER_ATR,
) -> StructuralStop | None:
    """Return a stop beyond the latest confirmed, entry-valid M15 pivot."""
    direction = str(signal or "").strip().upper()
    if direction not in {"BUY", "SELL"}:
        raise ValueError("signal must be BUY or SELL")
    entry = float(entry_price)
    atr_value = float(atr)
    buffer_ratio = float(buffer_atr)
    if not isfinite(entry) or entry <= 0:
        raise ValueError("entry_price must be finite and positive")
    if not isfinite(atr_value) or atr_value <= 0:
        return None
    if not isfinite(buffer_ratio) or buffer_ratio < 0:
        raise ValueError("buffer_atr must be finite and non-negative")
    if len(closed_rates) < SWING_LEFT_BARS + SWING_RIGHT_BARS + 1:
        return None

    field = "low" if direction == "BUY" else "high"
    confirmed_pivots: list[tuple[int, float, str | None]] = []
    for index in range(
        SWING_LEFT_BARS,
        len(closed_rates) - SWING_RIGHT_BARS,
    ):
        pivot = _value(closed_rates[index], field)
        neighbors = (
            list(closed_rates[index - SWING_LEFT_BARS:index])
            + list(closed_rates[index + 1:index + SWING_RIGHT_BARS + 1])
        )
        if direction == "BUY":
            confirmed = all(pivot < _value(row, field) for row in neighbors)
            eligible = pivot < entry
        else:
            confirmed = all(pivot > _value(row, field) for row in neighbors)
            eligible = pivot > entry
        if confirmed:
            confirmed_pivots.append(
                (index, pivot, _time(closed_rates[index]))
            )

    eligible_pivots = [
        pivot for pivot in confirmed_pivots
        if (pivot[1] < entry if direction == "BUY" else pivot[1] > entry)
    ]
    if not eligible_pivots:
        return None

    protected_pivots = [
        pivot
        for previous, pivot in zip(confirmed_pivots, confirmed_pivots[1:])
        if (
            pivot[1] > previous[1]
            if direction == "BUY"
            else pivot[1] < previous[1]
        )
        and pivot in eligible_pivots
    ]
    has_protected_pivot = bool(protected_pivots)
    selected = protected_pivots[-1] if has_protected_pivot else eligible_pivots[-1]
    _, anchor, anchor_time = selected
    buffer = atr_value * buffer_ratio
    stop = anchor - buffer if direction == "BUY" else anchor + buffer
    if stop <= 0 or (stop >= entry if direction == "BUY" else stop <= entry):
        return None
    return StructuralStop(
        signal=direction,
        anchor_price=anchor,
        anchor_time=anchor_time,
        stop_price=stop,
        buffer=buffer,
        selection_reason=(
            "LAST_PROTECTED_HIGHER_LOW"
            if direction == "BUY" and has_protected_pivot
            else "LAST_PROTECTED_LOWER_HIGH"
            if direction == "SELL" and has_protected_pivot
            else "LATEST_CONFIRMED_SWING_FALLBACK"
        ),
    )
