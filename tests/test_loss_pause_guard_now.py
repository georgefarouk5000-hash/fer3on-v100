from datetime import datetime, timezone

import pytest

import core.loss_pause_guard as loss_pause_guard


def test_evaluate_loss_pause_accepts_aware_now_and_uses_it_for_cooldown(
    monkeypatch, tmp_path
):
    now = datetime(2026, 12, 1, 1, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(loss_pause_guard, "_STATE_PATH", str(tmp_path / "guard.json"))
    monkeypatch.setattr(loss_pause_guard, "LOSS_PAUSE_ENABLED", True)
    monkeypatch.setattr(loss_pause_guard, "LOSS_PAUSE_TRIGGER", 1)
    monkeypatch.setattr(loss_pause_guard, "LOSS_PAUSE_REQUIRE_FRESH", True)
    monkeypatch.setattr(loss_pause_guard, "LOSS_PAUSE_COOLDOWN_SEC", 60)
    loss_pause_guard._save_state(
        {
            "consecutive_losses": 1,
            "last_loss_timestamp": 0.0,
            "last_loss_ticket": None,
            "pause_active": True,
            "pause_start_timestamp": now.timestamp() - 10,
            "last_signal_signature": "NONE|NONE|SELL",
            "pause_signal_baseline_captured": True,
        }
    )

    result = loss_pause_guard.evaluate_loss_pause(
        {"signal": "SELL", "structure": {"bias": "SELL"}},
        market_regime="RANGING",
        now=now,
    )

    assert not result["trading_allowed"]
    assert "cooldown_left=50s" in result["reason"]


def test_evaluate_loss_pause_rejects_naive_now():
    with pytest.raises(ValueError, match="timezone-aware"):
        loss_pause_guard.evaluate_loss_pause({}, now=datetime(2026, 12, 1, 1, 0))
