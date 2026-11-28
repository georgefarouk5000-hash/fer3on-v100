from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from core.mt5_time import (
    classify_market_status,
    describe_mt5_tick,
    infer_mt5_utc_offset_seconds,
    mt5_timestamp_to_utc,
)
from core.mt5_history_sync import _mt5_datetime_utc


def test_infers_live_two_hour_mt5_offset():
    utc_now = datetime(2026, 11, 9, 3, 12, tzinfo=timezone.utc)
    tick = SimpleNamespace(time=int(utc_now.timestamp()) + 2 * 60 * 60)

    assert infer_mt5_utc_offset_seconds(tick, utc_now=utc_now) == 2 * 60 * 60


def test_zero_offset_when_tick_is_already_utc():
    utc_now = datetime(2026, 11, 9, 3, 12, tzinfo=timezone.utc)
    tick = SimpleNamespace(time=int(utc_now.timestamp()))

    assert infer_mt5_utc_offset_seconds(tick, utc_now=utc_now) == 0


def test_unknown_offset_for_unaligned_tick_or_missing_tick():
    utc_now = datetime(2026, 11, 9, 3, 12, tzinfo=timezone.utc)

    assert infer_mt5_utc_offset_seconds(None, utc_now=utc_now) is None
    assert infer_mt5_utc_offset_seconds(
        SimpleNamespace(time=int(utc_now.timestamp()) + 10 * 60),
        utc_now=utc_now,
    ) is None


@pytest.mark.parametrize("tick_time", [float("nan"), float("inf"), float("-inf")])
def test_unknown_offset_for_non_finite_tick_time(tick_time):
    utc_now = datetime(2026, 11, 9, 3, 12, tzinfo=timezone.utc)

    assert infer_mt5_utc_offset_seconds(
        SimpleNamespace(time=tick_time),
        utc_now=utc_now,
    ) is None


def test_formats_raw_mt5_epoch_as_corrected_utc():
    utc_now = datetime(2026, 11, 9, 3, 12, tzinfo=timezone.utc)
    raw_bar_epoch = int(utc_now.timestamp()) + 2 * 60 * 60

    assert mt5_timestamp_to_utc(raw_bar_epoch, 2 * 60 * 60) == (
        "2026-11-09T03:12:00+00:00"
    )


def test_history_sync_converts_broker_time_to_utc():
    utc_now = datetime(2026, 11, 12, 11, 20, 42, tzinfo=timezone.utc)
    raw_mt5_time = int(utc_now.timestamp()) + 2 * 60 * 60

    assert _mt5_datetime_utc(raw_mt5_time, 2 * 60 * 60) == utc_now


def test_formats_mt5_epoch_encoded_as_iso_as_corrected_utc():
    assert mt5_timestamp_to_utc(
        "2026-11-09T05:12:00+00:00",
        2 * 60 * 60,
    ) == "2026-11-09T03:12:00+00:00"


def test_rejects_naive_reference_clock():
    with pytest.raises(ValueError, match="timezone-aware"):
        infer_mt5_utc_offset_seconds(
            SimpleNamespace(time=0),
            utc_now=datetime(2026, 11, 9, 3, 12),
        )


def test_tick_report_shows_market_closed_last_quote_age():
    utc_now = datetime(2026, 11, 9, 3, 12, tzinfo=timezone.utc)
    tick = SimpleNamespace(
        bid=3985.26,
        ask=3985.47,
        time=int(utc_now.timestamp()) - 30 * 60 + 2 * 60 * 60,
    )

    assert describe_mt5_tick(
        tick,
        utc_now=utc_now,
        offset_seconds=2 * 60 * 60,
    ) == {
        "bid": "3985.26",
        "ask": "3985.47",
        "tick_time_utc": "2026-11-09T02:42:00+00:00",
        "tick_age_seconds": "1800",
    }


def test_tick_report_marks_missing_quote_time_explicitly():
    now = datetime(2026, 11, 9, 3, 12, tzinfo=timezone.utc)

    assert describe_mt5_tick(
        None,
        utc_now=now,
        offset_seconds=None,
    )["bid"] == "unavailable"
    assert describe_mt5_tick(
        SimpleNamespace(bid=1.0, ask=1.1, time=now.timestamp()),
        utc_now=now,
        offset_seconds=None,
    )["tick_age_seconds"] == "unknown"


def test_market_status_identifies_weekly_close_and_disabled_symbol():
    quote = {"bid": "1.00", "ask": "1.10", "tick_age_seconds": "1"}
    assert classify_market_status(quote, weekly_market_close=True) == (
        "MARKET_CLOSED_WEEKLY"
    )
    assert classify_market_status(
        quote,
        trade_mode=0,
        disabled_trade_mode=0,
    ) == "MARKET_DISABLED"


def test_market_status_flags_stale_quote_without_claiming_market_closed():
    quote = {"bid": "1.00", "ask": "1.10", "tick_age_seconds": "180"}

    assert classify_market_status(quote) == (
        "NO_FRESH_QUOTES_POSSIBLE_MARKET_CLOSED"
    )
    assert classify_market_status(
        {**quote, "tick_age_seconds": "30"},
        trade_mode=4,
        full_trade_mode=4,
    ) == "QUOTES_UPDATING"


def test_market_status_uses_runtime_tick_observation_without_timezone():
    quote = {
        "bid": "1.00",
        "ask": "1.10",
        "tick_time_utc": "unknown",
        "tick_age_seconds": "unknown",
    }

    assert classify_market_status(
        quote,
        observed_tick_age_seconds=179,
    ) == "QUOTE_AGE_UNKNOWN"
    assert classify_market_status(
        quote,
        observed_tick_age_seconds=180,
    ) == "NO_TICK_UPDATES_POSSIBLE_MARKET_PAUSE_OR_FEED_FAILURE"
