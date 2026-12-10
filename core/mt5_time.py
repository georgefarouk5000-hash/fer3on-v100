from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from math import isfinite
from typing import Any


_MAX_UTC_OFFSET_SECONDS = 14 * 60 * 60
_OFFSET_GRANULARITY_SECONDS = 15 * 60
_MAX_OFFSET_RESIDUAL_SECONDS = 180
UNRESOLVED = "UNRESOLVED"
SERVER_TIMEZONE_ASSUMPTION = (
    "Unverified MetaQuotes server assumption: UTC+02:00 in winter, "
    "UTC+03:00 in summer"
)


def _nth_weekday_of_month(year: int, month: int, weekday: int, occurrence: int) -> date:
    first_day = date(year, month, 1)
    first_occurrence = first_day + timedelta(
        days=(weekday - first_day.weekday()) % 7
    )
    return first_occurrence + timedelta(days=7 * (occurrence - 1))


def _last_weekday_of_month(year: int, month: int, weekday: int) -> date:
    if month == 12:
        next_month = date(year + 1, 1, 1)
    else:
        next_month = date(year, month + 1, 1)
    last_day = next_month - timedelta(days=1)
    return last_day - timedelta(days=(last_day.weekday() - weekday) % 7)


def _dst_uncertainty_windows(year: int) -> tuple[tuple[date, date], tuple[date, date]]:
    us_spring_start = _nth_weekday_of_month(year, 3, 6, 2)
    eu_spring_start = _last_weekday_of_month(year, 3, 6)
    eu_fall_end = _last_weekday_of_month(year, 10, 6)
    us_fall_end = _nth_weekday_of_month(year, 11, 6, 1)
    return (
        (us_spring_start, eu_spring_start),
        (eu_fall_end, us_fall_end),
    )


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


def server_epoch_to_utc(value: Any) -> datetime | str:
    """Convert using an unverified +02/+03 assumption outside US/EU DST gaps."""
    try:
        epoch = float(value)
    except (TypeError, ValueError, OverflowError):
        return UNRESOLVED
    if not isfinite(epoch):
        return UNRESOLVED

    try:
        server_wall_time = datetime.fromtimestamp(epoch, timezone.utc)
    except (OverflowError, OSError, ValueError):
        return UNRESOLVED

    server_date = server_wall_time.date()
    spring_window, fall_window = _dst_uncertainty_windows(server_date.year)
    if any(
        start <= server_date <= end
        for start, end in (spring_window, fall_window)
    ):
        return UNRESOLVED

    summer_time = spring_window[1] < server_date < fall_window[0]
    offset_seconds = 3 * 60 * 60 if summer_time else 2 * 60 * 60
    try:
        return datetime.fromtimestamp(epoch - offset_seconds, timezone.utc)
    except (OverflowError, OSError, ValueError):
        return UNRESOLVED


def mt5_tick_time_fields(
    tick: Any,
    *,
    utc_now: datetime,
) -> dict[str, Any]:
    """Return audit fields from a tick observed after order confirmation."""
    unresolved = {
        "server_time": "",
        "server_epoch": "",
        "server_epoch_ms": "",
        "utc_time": "",
        "time_offset_seconds": "",
        "server_timezone_assumption": SERVER_TIMEZONE_ASSUMPTION,
        "date_source": UNRESOLVED,
    }
    if utc_now.tzinfo is None:
        raise ValueError("utc_now must be timezone-aware")

    raw_tick_time = getattr(tick, "time", None)
    try:
        tick_epoch = float(raw_tick_time)
    except (TypeError, ValueError, OverflowError):
        return unresolved
    if not isfinite(tick_epoch):
        return unresolved

    try:
        server_wall_time = datetime.fromtimestamp(tick_epoch, timezone.utc)
    except (OverflowError, OSError, ValueError):
        return unresolved

    raw_tick_time_msc = getattr(tick, "time_msc", None)
    try:
        tick_epoch_ms = int(raw_tick_time_msc)
    except (TypeError, ValueError, OverflowError):
        tick_epoch_ms = 0
    if tick_epoch_ms > 0:
        server_wall_time = datetime.fromtimestamp(
            tick_epoch_ms / 1000,
            timezone.utc,
        )

    offset_seconds = infer_mt5_utc_offset_seconds(tick, utc_now=utc_now)
    if offset_seconds is None:
        fallback_epoch = (
            tick_epoch_ms / 1000 if tick_epoch_ms > 0 else tick_epoch
        )
        converted = server_epoch_to_utc(fallback_epoch)
        if converted == UNRESOLVED:
            return {
                **unresolved,
                "server_time": server_wall_time.replace(tzinfo=None).isoformat(),
                "server_epoch": str(int(tick_epoch)),
                "server_epoch_ms": str(tick_epoch_ms) if tick_epoch_ms > 0 else "",
            }
        offset_seconds = int(
            (
                server_wall_time.replace(tzinfo=None)
                - converted.replace(tzinfo=None)
            ).total_seconds()
        )
        utc_epoch = (
            tick_epoch_ms / 1000 if tick_epoch_ms > 0 else tick_epoch
        ) - offset_seconds
        utc_time = datetime.fromtimestamp(utc_epoch, timezone.utc)
        date_source = "BOT_TICK_TIMEZONE_FALLBACK"
    else:
        utc_time = datetime.fromtimestamp(
            (tick_epoch_ms / 1000 if tick_epoch_ms > 0 else tick_epoch)
            - offset_seconds,
            timezone.utc,
        )
        date_source = "BOT_TICK_POST_CONFIRMATION"

    return {
        "server_time": server_wall_time.replace(tzinfo=None).isoformat(),
        "server_epoch": str(int(tick_epoch)),
        "server_epoch_ms": str(tick_epoch_ms) if tick_epoch_ms > 0 else "",
        "utc_time": utc_time.isoformat(),
        "time_offset_seconds": offset_seconds,
        "server_timezone_assumption": (
            "Measured from post-confirmation tick"
            if date_source == "BOT_TICK_POST_CONFIRMATION"
            else SERVER_TIMEZONE_ASSUMPTION
        ),
        "date_source": date_source,
    }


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
