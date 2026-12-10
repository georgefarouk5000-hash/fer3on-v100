from core.fer3on_plus2_strategy import (
    DAY_SECONDS,
    STRATEGY_ID,
    aggregate_d1,
    is_inside_bar,
    window_state,
)

DAY0 = 1_700_000_000 - (1_700_000_000 + 7200) % DAY_SECONDS  # a 22:00 UTC boundary


def _day(idx, high, low):
    return {"time": DAY0 + idx * DAY_SECONDS, "open": low, "high": high, "low": low, "close": high}


def test_strategy_id():
    assert STRATEGY_ID == "FER3ON_PLUS2"


def test_inside_bar_definition():
    assert is_inside_bar(_day(1, 10, 5), _day(0, 12, 4))
    assert is_inside_bar(_day(1, 12, 4), _day(0, 12, 4))
    assert not is_inside_bar(_day(1, 13, 5), _day(0, 12, 4))


def test_aggregate_d1_uses_22_utc_day_start():
    bars = []
    for i in range(96 * 3):
        t = DAY0 + i * 900
        bars.append({"time": t, "open": 1, "high": 2 + i, "low": 0, "close": 1})
    days = aggregate_d1(bars)
    assert [d["time"] for d in days] == [DAY0 + DAY_SECONDS, DAY0 + 2 * DAY_SECONDS]
    assert days[0]["high"] == 2 + 96 + 95


def test_window_no_entry_on_inside_day_and_two_day_window():
    d1 = [_day(0, 12, 4), _day(1, 10, 6)]
    d1.append(_day(2, 20, 1))
    # inside day is index 1; last closed is index 2 -> window day 2
    now = d1[2]["time"] + DAY_SECONDS
    ok, _ = window_state(d1, now)
    assert ok
    d1.append(_day(3, 30, 0))
    ok, _ = window_state(d1, d1[3]["time"] + DAY_SECONDS)
    assert not ok


def test_window_restarts_on_new_inside_bar():
    d1 = [_day(0, 12, 4), _day(1, 10, 6), _day(2, 20, 1), _day(3, 15, 5)]
    ok, why = window_state(d1, d1[3]["time"] + DAY_SECONDS)
    assert ok and why.endswith("DAY_1")


def test_weekend_gap_expires_window():
    d1 = [_day(0, 12, 4), _day(1, 10, 6), _day(2, 20, 1)]
    d1[2]["time"] += 2 * DAY_SECONDS  # weekend gap
    ok, _ = window_state(d1, d1[2]["time"] + DAY_SECONDS)
    assert not ok
