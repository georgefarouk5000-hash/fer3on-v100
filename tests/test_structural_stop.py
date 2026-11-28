from core.structural_stop import latest_confirmed_m15_stop


def _rates(*, lows=None, highs=None):
    lows = lows or [10, 9, 8, 9, 10, 9, 7, 8, 9, 8, 6, 8, 9, 10, 11]
    highs = highs or [20 - low for low in lows]
    return [
        {"time": index * 900, "low": low, "high": high}
        for index, (low, high) in enumerate(zip(lows, highs))
    ]


def test_buy_uses_last_protected_higher_low_instead_of_latest_lower_low():
    lows = [10, 9, 8, 9, 10, 11, 9, 11, 10, 9, 6, 8, 9, 10, 11]
    result = latest_confirmed_m15_stop(
        _rates(lows=lows),
        signal="BUY",
        entry_price=12,
        atr=1,
    )

    assert result is not None
    assert result.anchor_price == 9
    assert result.stop_price == 8.9
    assert result.selection_reason == "LAST_PROTECTED_HIGHER_LOW"


def test_sell_uses_last_protected_lower_high_instead_of_latest_higher_high():
    highs = [5, 6, 8, 7, 6, 8, 10, 9, 8, 8, 9, 7, 8, 9, 11, 10, 9]
    lows = [high - 10 for high in highs]
    result = latest_confirmed_m15_stop(
        _rates(lows=lows, highs=highs),
        signal="SELL",
        entry_price=7,
        atr=1,
    )

    assert result is not None
    assert result.anchor_price == 9
    assert result.stop_price == 9.1
    assert result.selection_reason == "LAST_PROTECTED_LOWER_HIGH"


def test_uses_latest_confirmed_pivot_when_no_protected_swing_exists():
    lows = [12, 11, 10, 11, 12, 10, 9, 10, 11, 9, 8, 9, 10]
    result = latest_confirmed_m15_stop(
        _rates(lows=lows),
        signal="BUY",
        entry_price=13,
        atr=1,
    )

    assert result is not None
    assert result.anchor_price == 8
    assert result.selection_reason == "LATEST_CONFIRMED_SWING_FALLBACK"


def test_adaptive_stop_uses_protected_m15_swing_without_fixed_price_cap(monkeypatch):
    import core.adaptive_sl_tp_engine as engine
    from core.settings import SLTP_MODE_ADAPTIVE

    monkeypatch.setattr(engine, "SLTP_MODE", SLTP_MODE_ADAPTIVE)
    m15_structure = {
        "swing_lows": [
            {"index": 2, "price": 60, "label": "LL"},
            {"index": 5, "price": 70, "label": "HL"},
            {"index": 8, "price": 65, "label": "LL"},
        ],
        "swing_highs": [{"index": 6, "price": 105, "label": "HH"}],
        "protected_low": {
            "index": 5,
            "price": 70,
            "label": "HL",
            "kind": "protected_low",
        },
    }

    result = engine.calculate_adaptive_sl_tp(
        atr=1,
        strategy="SMC",
        entry_price=100,
        signal="BUY",
        stop_structure_analysis=m15_structure,
        structure_atr=1,
        stop_timeframe="M15",
        require_structural_stop=True,
    )

    assert result["stop_valid"]
    assert result["selected_swing"] == 70
    assert result["sl_distance"] > 15
    assert result["stop_selection_reason"] == "LAST_PROTECTED_HIGHER_LOW"
    assert result["stop_distance_cap_applied"] is False
