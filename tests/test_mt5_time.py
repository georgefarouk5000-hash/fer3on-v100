from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from core.mt5_time import (
    classify_market_status,
    describe_mt5_tick,
    infer_mt5_utc_offset_seconds,
    mt5_timestamp_to_utc,
    mt5_tick_time_fields,
    server_epoch_to_utc,
    UNRESOLVED,
)
from core.mt5_history_sync import _mt5_datetime_utc, _mt5_time_offset_seconds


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


@pytest.mark.parametrize(
    "server_time",
    [
        datetime(2026, 3, 8, 0, 0, tzinfo=timezone.utc),
        datetime(2026, 3, 29, 23, 59, tzinfo=timezone.utc),
        datetime(2026, 10, 25, 0, 0, tzinfo=timezone.utc),
        datetime(2026, 11, 1, 23, 59, tzinfo=timezone.utc),
        datetime(2025, 3, 9, 0, 0, tzinfo=timezone.utc),
        datetime(2025, 3, 30, 23, 59, tzinfo=timezone.utc),
        datetime(2025, 10, 26, 0, 0, tzinfo=timezone.utc),
        datetime(2025, 11, 2, 23, 59, tzinfo=timezone.utc),
        datetime(2027, 3, 14, 0, 0, tzinfo=timezone.utc),
        datetime(2027, 3, 28, 23, 59, tzinfo=timezone.utc),
        datetime(2027, 10, 31, 0, 0, tzinfo=timezone.utc),
        datetime(2027, 11, 7, 23, 59, tzinfo=timezone.utc),
    ],
)
def test_server_epoch_is_unresolved_inside_dst_uncertainty_windows(server_time):
    assert server_epoch_to_utc(server_time.timestamp()) == UNRESOLVED


def test_server_epoch_uses_unverified_offset_outside_dst_windows():
    server_time = datetime(2026, 7, 15, 12, 0, tzinfo=timezone.utc)

    assert server_epoch_to_utc(server_time.timestamp()) == datetime(
        2026, 7, 15, 9, 0, tzinfo=timezone.utc
    )


@pytest.mark.parametrize(
    "server_time, expected_utc",
    [
        (
            datetime(2025, 7, 15, 12, 0, tzinfo=timezone.utc),
            datetime(2025, 7, 15, 9, 0, tzinfo=timezone.utc),
        ),
        (
            datetime(2027, 7, 15, 12, 0, tzinfo=timezone.utc),
            datetime(2027, 7, 15, 9, 0, tzinfo=timezone.utc),
        ),
        (
            datetime(2025, 1, 15, 12, 0, tzinfo=timezone.utc),
            datetime(2025, 1, 15, 10, 0, tzinfo=timezone.utc),
        ),
        (
            datetime(2027, 1, 15, 12, 0, tzinfo=timezone.utc),
            datetime(2027, 1, 15, 10, 0, tzinfo=timezone.utc),
        ),
    ],
)
def test_server_epoch_uses_assumed_offset_for_multiple_years(
    server_time, expected_utc
):
    assert server_epoch_to_utc(server_time.timestamp()) == expected_utc


def test_history_sync_uses_server_offset_instead_of_zero():
    server_time = datetime(2026, 11, 12, 11, 20, 42, tzinfo=timezone.utc)
    converted = _mt5_datetime_utc(server_time.timestamp(), offset_seconds=0)

    assert converted == datetime(2026, 11, 12, 9, 20, 42, tzinfo=timezone.utc)
    assert _mt5_time_offset_seconds(server_time.timestamp(), converted) == 7200


def test_history_sync_keeps_dst_uncertainty_unresolved():
    server_time = datetime(2026, 3, 15, 11, 20, 42, tzinfo=timezone.utc)

    assert _mt5_datetime_utc(server_time.timestamp()) == UNRESOLVED


def test_post_confirmation_tick_uses_zone_fallback_outside_dst_windows():
    server_time = datetime(2026, 7, 15, 12, 0, tzinfo=timezone.utc)
    fields = mt5_tick_time_fields(
        SimpleNamespace(time=int(server_time.timestamp())),
        utc_now=datetime(2026, 7, 14, 12, 0, tzinfo=timezone.utc),
    )

    assert fields["utc_time"] == "2026-07-15T09:00:00+00:00"
    assert fields["time_offset_seconds"] == 3 * 60 * 60
    assert fields["date_source"] == "BOT_TICK_TIMEZONE_FALLBACK"


def test_post_confirmation_tick_prefers_measured_offset():
    utc_now = datetime(2026, 7, 15, 9, 0, tzinfo=timezone.utc)
    tick_epoch = int(utc_now.timestamp()) + 3 * 60 * 60
    fields = mt5_tick_time_fields(
        SimpleNamespace(time=tick_epoch, time_msc=tick_epoch * 1000 + 250),
        utc_now=utc_now,
    )

    assert fields["utc_time"] == "2026-07-15T09:00:00.250000+00:00"
    assert fields["time_offset_seconds"] == 3 * 60 * 60
    assert fields["date_source"] == "BOT_TICK_POST_CONFIRMATION"
    assert fields["server_epoch_ms"] == str(tick_epoch * 1000 + 250)


def test_post_confirmation_tick_fallback_is_unresolved_in_dst_window():
    server_time = datetime(2026, 3, 15, 12, 0, tzinfo=timezone.utc)
    utc_now = datetime(2026, 3, 14, 12, 0, tzinfo=timezone.utc)
    fields = mt5_tick_time_fields(
        SimpleNamespace(time=int(server_time.timestamp())),
        utc_now=utc_now,
    )

    assert fields["utc_time"] == ""
    assert fields["date_source"] == UNRESOLVED


def test_tick_milliseconds_crossing_into_dst_window_stays_unresolved():
    tick_epoch = int(datetime(
        2026, 3, 7, 23, 59, 59, tzinfo=timezone.utc
    ).timestamp())
    tick_epoch_ms = int(datetime(
        2026, 3, 8, 0, 0, 0, 250000, tzinfo=timezone.utc
    ).timestamp() * 1000)
    fields = mt5_tick_time_fields(
        SimpleNamespace(time=tick_epoch, time_msc=tick_epoch_ms),
        utc_now=datetime(2026, 3, 6, 23, 59, 59, tzinfo=timezone.utc),
    )

    assert fields["utc_time"] == ""
    assert fields["date_source"] == UNRESOLVED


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
