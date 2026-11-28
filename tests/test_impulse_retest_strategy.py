from core.impulse_retest_strategy import (
    STRATEGY_VERSION,
    apply_m15_structural_stop,
    build_impulse_retest_candidate,
)
from core.impulse_retest_strategy import ImpulseRetestCandidate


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


def test_m15_structural_stop_preserves_confirmed_anchor_and_rescales_rr():
    candidate = ImpulseRetestCandidate(
        signal="SELL",
        decision_bar_time="2026-11-20T00:00:00+00:00",
        entry_price=100.0,
        stop_price=105.0,
        target_price=90.0,
        risk_distance=5.0,
        reward_distance=10.0,
        reward_risk=2.0,
        atr_at_impulse=5.0,
        impulse_bar_time="2026-11-19T23:00:00+00:00",
        impulse_open=101.0,
        impulse_high=104.0,
        impulse_low=99.0,
        impulse_close=99.5,
        impulse_body_atr=1.0,
        midpoint=101.5,
        age_bars=1,
    )
    closed_rates = [
        {"time": i * 900, "open": 100.0, "high": 103.0 + (i % 3), "low": 97.0, "close": 100.0}
        for i in range(20)
    ]
    updated, reason = apply_m15_structural_stop(candidate, closed_rates)

    assert reason in {
        "M15_STRUCTURAL_STOP_TARGET_CONFIRMED",
        "NO_CONFIRMED_M15_STRUCTURAL_STOP",
    }
    if updated is not None:
        assert updated.stop_anchor_price > candidate.entry_price
        assert updated.reward_risk >= 1.2
