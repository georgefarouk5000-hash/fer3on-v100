from __future__ import annotations

from datetime import datetime, timezone
from math import isfinite
from typing import Any


_MAX_UTC_OFFSET_SECONDS = 14 * 60 * 60
_OFFSET_GRANULARITY_SECONDS = 15 * 60
_MAX_OFFSET_RESIDUAL_SECONDS = 180


def infer_mt5_utc_offset_seconds(
    tick: Any,
    *,
    utc_now: datetime | None = None,
) -> int | None:
    """Infer a likely MT5 server offset from a live tick without fixing a broker zone."""
    raw_tick_time = getattr(tick, "time", None)
    if raw_tick_time is None:
        return None

    try:
        tick_epoch = float(raw_tick_time)
    except (TypeError, ValueError, OverflowError):
        return None
    if not isfinite(tick_epoch):
        return None

    reference = utc_now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        raise ValueError("utc_now must be timezone-aware")
    delta = tick_epoch - reference.timestamp()
    offset = round(delta / _OFFSET_GRANULARITY_SECONDS) * _OFFSET_GRANULARITY_SECONDS
    if (
        abs(offset) > _MAX_UTC_OFFSET_SECONDS
        or abs(delta - offset) > _MAX_OFFSET_RESIDUAL_SECONDS
    ):
        return None
    return int(offset)


def mt5_timestamp_to_utc(value: Any, offset_seconds: int) -> str:
    """Format an MT5 timestamp as UTC using the offset inferred from its live tick."""
    if isinstance(value, datetime):
        normalized = value
        if normalized.tzinfo is None:
            normalized = normalized.replace(tzinfo=timezone.utc)
        timestamp = normalized.timestamp()
    else:
        try:
            timestamp = float(value)
        except (TypeError, ValueError, OverflowError):
            text = str(value).strip()
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            timestamp = parsed.timestamp()
    return datetime.fromtimestamp(
        timestamp - int(offset_seconds),
        timezone.utc,
    ).isoformat()


def describe_mt5_tick(
    tick: Any,
    *,
    utc_now: datetime,
    offset_seconds: int | None,
) -> dict[str, str]:
    """Describe the last MT5 quote without assuming the market is open."""
    if utc_now.tzinfo is None:
        raise ValueError("utc_now must be timezone-aware")
    if tick is None:
        return {
            "bid": "unavailable",
            "ask": "unavailable",
            "tick_time_utc": "unknown",
            "tick_age_seconds": "unknown",
        }

    quote: dict[str, str] = {}
    for field in ("bid", "ask"):
        try:
            value = float(getattr(tick, field))
        except (AttributeError, TypeError, ValueError, OverflowError):
            quote[field] = "unavailable"
            continue
        quote[field] = f"{value:.2f}" if isfinite(value) and value > 0 else "unavailable"

    raw_tick_time = getattr(tick, "time", None)
    if raw_tick_time is None or offset_seconds is None:
        quote["tick_time_utc"] = "unknown"
        quote["tick_age_seconds"] = "unknown"
        return quote
    try:
        tick_time_utc = datetime.fromisoformat(
            mt5_timestamp_to_utc(raw_tick_time, offset_seconds)
        )
    except (TypeError, ValueError, OverflowError, OSError):
        quote["tick_time_utc"] = "unknown"
        quote["tick_age_seconds"] = "unknown"
        return quote

    age_seconds = int((utc_now - tick_time_utc).total_seconds())
    quote["tick_time_utc"] = tick_time_utc.isoformat(timespec="seconds")
    quote["tick_age_seconds"] = str(age_seconds)
    return quote


def classify_market_status(
    quote: dict[str, str],
    *,
    observed_tick_age_seconds: int | None = None,
    trade_mode: Any = None,
    disabled_trade_mode: Any = None,
    close_only_trade_mode: Any = None,
    full_trade_mode: Any = None,
    weekly_market_close: bool = False,
    stale_after_seconds: int = 180,
) -> str:
    """Classify quote availability without mistaking a stale quote for proof of closure."""
    if weekly_market_close:
        return "MARKET_CLOSED_WEEKLY"
    if trade_mode is not None and disabled_trade_mode is not None:
        if trade_mode == disabled_trade_mode:
            return "MARKET_DISABLED"
        if close_only_trade_mode is not None and trade_mode == close_only_trade_mode:
            return "CLOSE_ONLY"

    if (
        observed_tick_age_seconds is not None
        and observed_tick_age_seconds >= max(1, int(stale_after_seconds))
    ):
        return "NO_TICK_UPDATES_POSSIBLE_MARKET_PAUSE_OR_FEED_FAILURE"

    raw_age = quote.get("tick_age_seconds")
    try:
        age_seconds = int(raw_age) if raw_age is not None else None
    except (TypeError, ValueError, OverflowError):
        age_seconds = None

    if quote.get("bid") == "unavailable" or quote.get("ask") == "unavailable":
        return "TICK_UNAVAILABLE"
    if age_seconds is None:
        return "QUOTE_AGE_UNKNOWN"
    if age_seconds < 0:
        return "TICK_TIME_INVALID"
    if age_seconds >= max(1, int(stale_after_seconds)):
        return "NO_FRESH_QUOTES_POSSIBLE_MARKET_CLOSED"
    if full_trade_mode is not None and trade_mode != full_trade_mode:
        return "TRADE_MODE_UNKNOWN"
    return "QUOTES_UPDATING"
