from core.impulse_retest_strategy import (
    STRATEGY_VERSION,
    build_impulse_retest_candidate,
)


def test_impulse_retest_waits_for_enough_closed_bars():
    candidate, reason = build_impulse_retest_candidate(
        [{"open": 100, "high": 101, "low": 99, "close": 100}],
        buy_entry=100,
        sell_entry=100,
    )
    assert candidate is None
    assert reason == "INSUFFICIENT_CLOSED_M15_BARS"


def test_impulse_retest_module_version_is_stable():
    assert STRATEGY_VERSION == "impulse-retest-0.2.0"
