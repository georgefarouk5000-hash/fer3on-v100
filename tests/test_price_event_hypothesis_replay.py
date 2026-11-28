from __future__ import annotations

import pandas as pd

from testing.price_event_hypothesis_replay import (
    Candidate,
    _metrics,
    _simulate_candidate,
    generate_candidates,
)


def _compressed_history() -> pd.DataFrame:
    rows = []
    for index in range(60):
        if index < 20:
            high, low = 101.0, 99.0
        else:
            high, low = 100.05, 99.95
        close = 100.0
        rows.append(
            {
                "Date": pd.Timestamp("2025-01-01") + pd.Timedelta(minutes=15 * index),
                "Open": close,
                "High": high,
                "Low": low,
                "Close": close,
                "Volume": 1.0,
            }
        )
    return pd.DataFrame(rows)


def test_compression_breakout_uses_closed_bar_and_next_open():
    frame = _compressed_history()
    frame.loc[59, ["Open", "High", "Low", "Close"]] = [100.0, 100.8, 100.0, 100.6]
    frame.loc[60, ["Open", "High", "Low", "Close"]] = [100.7, 100.9, 100.6, 100.8]

    candidates, _ = generate_candidates(frame)
    signal = next(
        item
        for item in candidates
        if item.hypothesis == "COMPRESSION_BREAKOUT"
    )

    assert signal.signal_index == 59
    assert signal.entry_index == 60
    assert signal.entry_price == 100.7
    assert signal.direction == 1


def test_failed_breakout_reclaim_requires_close_inside_prior_channel():
    frame = _compressed_history()
    frame.loc[59, ["Open", "High", "Low", "Close"]] = [100.0, 100.8, 99.96, 100.0]
    frame.loc[60, ["Open", "High", "Low", "Close"]] = [99.9, 100.0, 99.8, 99.9]

    candidates, _ = generate_candidates(frame)
    signal = next(
        item
        for item in candidates
        if item.hypothesis == "FAILED_BREAKOUT_RECLAIM"
    )

    assert signal.signal_index == 59
    assert signal.entry_index == 60
    assert signal.direction == -1


def test_ambiguous_stop_and_target_is_resolved_conservatively():
    frame = pd.DataFrame(
        [
            {"Open": 100.0, "High": 100.1, "Low": 99.9, "Close": 100.0},
            {"Open": 100.0, "High": 102.0, "Low": 98.0, "Close": 100.0},
        ]
    )
    candidate = Candidate(
        hypothesis="COMPRESSION_BREAKOUT",
        signal_index=0,
        entry_index=1,
        direction=1,
        signal_time=pd.Timestamp("2025-01-01"),
        entry_time=pd.Timestamp("2025-01-01 00:15"),
        entry_price=100.0,
        stop_price=99.0,
        risk_distance=1.0,
        target_price=101.5,
        atr_at_signal=1.0,
    )

    exit_index, exit_price, reason = _simulate_candidate(candidate, frame, 5)

    assert exit_index == 1
    assert exit_price == 99.0
    assert reason == "AMBIGUOUS_STOP_FIRST"


def test_equity_drawdown_is_capped_at_ruin():
    result = _metrics([-500.0, 1.0])

    assert result["account_ruined_at_0_25pct_risk"]
    assert result["ruined_trade_index"] == 1
    assert result["max_drawdown_at_0_25pct_risk"] == 1.0
