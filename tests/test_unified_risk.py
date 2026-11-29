import types

from core import unified_risk as ur
from core.donchian import runtime


def test_hypothetical_outcome_sell_buy_and_tie():
    sell = {"ts": 100, "direction": "SELL", "entry": 100.0, "sl": 110.0, "tp": 80.0, "volume": 0.01}
    bars = [{"time": 120, "high": 105, "low": 95}, {"time": 180, "high": 106, "low": 79}]
    assert ur.hypothetical_outcome(sell, bars)["outcome"] == "TP"
    assert ur.hypothetical_outcome(sell, bars)["pnl_usd"] == 20.0     # (100-80)*0.01*100
    buy = {"ts": 100, "direction": "BUY", "entry": 100.0, "sl": 90.0, "tp": 120.0, "volume": 0.01}
    assert ur.hypothetical_outcome(buy, [{"time": 150, "high": 121, "low": 89}])["outcome"] == "SL"  # tie -> SL
    assert ur.hypothetical_outcome(buy, [{"time": 50, "high": 130, "low": 80}]) is None   # before block time


def test_block_log_and_resolver_round_trip(tmp_path):
    ur.log_filter_block(filter_name="D1_ADX_NOT_RISING", strategy="DONCHIAN", direction="BUY", entry=100,
                        sl=90, tp=130, now=1000, block_log=str(tmp_path / "b.jsonl"))
    n = ur.resolve_blocks(lambda start: [{"time": 1100, "high": 131, "low": 99}], now=2000,
                          block_log=str(tmp_path / "b.jsonl"), resolved_log=str(tmp_path / "r.jsonl"))
    assert n == 1
    assert ur.resolve_blocks(lambda s: [{"time": 1100, "high": 131, "low": 99}], now=2000,
                             block_log=str(tmp_path / "b.jsonl"), resolved_log=str(tmp_path / "r.jsonl")) == 0
    rec = ur._read(str(tmp_path / "r.jsonl"))[0]
    assert rec["outcome"] == "TP" and rec["reason"] == "D1_ADX_NOT_RISING"


# ---- Donchian live path with the unified gate (mirrors runtime.run_donchian) ----
import os
from core.donchian import runtime


class _Mt5:
    TIMEFRAME_H1, TIMEFRAME_D1, TIMEFRAME_M1 = 1, 2, 3
    ORDER_TYPE_BUY, ORDER_TYPE_SELL, TRADE_ACTION_DEAL, ORDER_TIME_GTC, ORDER_FILLING_IOC = 0, 1, 1, 0, 1
    DEAL_ENTRY_IN = 0

    def __init__(self, h1, d1, positions=()):
        self.h1, self.d1, self.positions, self.sent = h1, d1, list(positions), []

    def copy_rates_from_pos(self, s, tf, pos, n): return self.h1 if tf == 1 else self.d1
    def copy_rates_range(self, *a): return []
    def history_deals_get(self, a, b): return []
    def positions_get(self, symbol=None): return self.positions
    def symbol_info_tick(self, s): return types.SimpleNamespace(ask=3500.2, bid=3500.0)
    def symbol_info(self, s): return types.SimpleNamespace(trade_stops_level=0, point=0.01, digits=2, volume_min=0.01,
                                                          volume_step=0.01, filling_mode=1)
    def order_send(self, req):
        self.sent.append(req); return types.SimpleNamespace(retcode=10009, order=1, price=req["price"], comment="ok")


def _setup(tmp_path, monkeypatch, rising=True):
    from core.donchian import signal
    monkeypatch.chdir(tmp_path)
    runtime._last_bar_time = None
    runtime._last_resolve = 1e18      # skip resolver
    monkeypatch.setattr(runtime, "STOP_FILE", str(tmp_path / "STOP"))
    monkeypatch.setattr(runtime, "STATE_PATH", str(tmp_path / "state.json"))
    monkeypatch.setattr(runtime, "LOG_PATH", str(tmp_path / "events.jsonl"))
    monkeypatch.setattr(runtime, "d1_adx_rising", lambda b: rising)
    monkeypatch.setattr(ur, "BLOCK_LOG", str(tmp_path / "b.jsonl"))
    # H1 bars: flat then a breakout bar with large range so 2*ATR stop is about $20
    h1 = [{"time": 1_800_000_000 + i * 3600, "high": 3500.0 + (i % 2) * 10, "low": 3480.0 + (i % 2) * 10,
           "close": 3490.0} for i in range(120)]
    h1[-1] = {**h1[-1], "high": 3540.0, "close": 3535.0}
    return h1


def test_donchian_adx_block_is_logged_for_hypothetical_outcome(tmp_path, monkeypatch):
    h1 = _setup(tmp_path, monkeypatch, rising=False)
    m = _Mt5(h1, [])
    runtime.run_donchian("XAUUSD", m, {"enabled": True, "magic": 1, "risk_pct": 5.0, "max_lot": 0.2},
                         lambda: 1000.0)
    assert not m.sent
    rec = ur._read(str(tmp_path / "b.jsonl"))
    assert len(rec) == 1 and rec[0]["reason"] == "D1_ADX_NOT_RISING" and rec[0]["strategy"] == "DONCHIAN"
    assert rec[0]["sl"] < rec[0]["entry"] < rec[0]["tp"]          # BUY: sl below, tp above


def test_donchian_sizing_unchanged_at_1000_and_nothing_else_blocks(tmp_path, monkeypatch):
    """Balance $1000, risk 5% as before: lot comes from the stop, order is sent, no new gate in the way."""
    h1 = _setup(tmp_path, monkeypatch, rising=True)
    m = _Mt5(h1, [])
    # another strategy already traded this bar and a position is open: must NOT stop Donchian
    m.positions = [types.SimpleNamespace(magic=999, price_open=3500.0, sl=3400.0, volume=0.05)]
    out = runtime.run_donchian("XAUUSD", m, {"enabled": True, "magic": 1, "risk_pct": 5.0, "max_lot": 0.2},
                               lambda: 1000.0)
    assert out is not None and len(m.sent) == 1
    req = m.sent[0]
    stop = abs(req["price"] - req["sl"])
    assert req["volume"] == runtime.lot_size(1000.0, 5.0, 1, stop, 0.01, 0.01, 0.2)


def test_sell_gets_same_adx_block_log_mirrored(tmp_path, monkeypatch):
    h1 = _setup(tmp_path, monkeypatch, rising=False)
    h1 = [{**b, "high": 7000 - b["low"], "low": 7000 - b["high"], "close": 7000 - b["close"]} for b in h1]
    runtime.run_donchian("XAUUSD", _Mt5(h1, []), {"enabled": True, "magic": 1, "risk_pct": 5.0}, lambda: 1000.0)
    rec = ur._read(str(tmp_path / "b.jsonl"))[0]
    assert rec["direction"] == "SELL" and rec["tp"] < rec["entry"] < rec["sl"]


def test_structure_stop_timeframe_is_per_strategy_daily_m30():
    import main
    from core import settings as st
    original, saved = main.mt5, dict(st.STRUCTURE_STOP_TIMEFRAMES)
    main.mt5 = types.SimpleNamespace(TIMEFRAME_M15=15, TIMEFRAME_M30=30, TIMEFRAME_H1=16385, TIMEFRAME_M5=5)
    try:
        assert st.STRUCTURE_STOP_TIMEFRAMES["DAILY"] == "M30"            # owner order 2026-11-30 1:31 AM: DAILY on M30
        assert st.STRUCTURE_STOP_MIN_ATR["DAILY"] == 1.5
        assert main._structure_stop_timeframe("DAILY") == ("M30", 30)
        st.STRUCTURE_STOP_TIMEFRAMES["DAILY"] = "M15"
        assert main._structure_stop_timeframe("DAILY") == ("M15", 15)         # M15 stays available via setting
        assert main._structure_stop_timeframe("UNLISTED") == ("M15", 15)       # default M15
        st.STRUCTURE_STOP_TIMEFRAMES["DAILY"] = "H1"
        assert main._structure_stop_timeframe("DAILY") == ("H1", 16385)
        assert main._structure_stop_timeframe("TSM") == ("M15", 15)            # per strategy
        st.STRUCTURE_STOP_TIMEFRAMES["DAILY"] = "M15"
        assert main._structure_stop_timeframe("DAILY") == ("M15", 15)
        st.STRUCTURE_STOP_TIMEFRAMES["DAILY"] = "nonsense"
        assert main._structure_stop_timeframe("DAILY") == ("M15", 15)
    finally:
        st.STRUCTURE_STOP_TIMEFRAMES.clear(); st.STRUCTURE_STOP_TIMEFRAMES.update(saved)
        main.mt5 = original


# ---- minimum-distance swing rule (same engine DAILY uses) ----
from core.adaptive_sl_tp_engine import calculate_adaptive_sl_tp


def _stop(sig, entry, min_atr, lows, highs, atr=4.0):
    a = {"swing_lows": [{"price": p} for p in lows], "swing_highs": [{"price": p} for p in highs],
         "protected_low": {"price": max(lows), "kind": "x"} if lows else None,
         "protected_high": {"price": min(highs), "kind": "x"} if highs else None}
    return calculate_adaptive_sl_tp(atr=10.0, strategy="DAILY", entry_price=entry, signal=sig,
                                    structure_analysis=a, stop_structure_analysis=a, structure_atr=atr,
                                    stop_timeframe="M15", require_structural_stop=True,
                                    min_swing_distance_atr=min_atr)


def test_buy_uses_earlier_swing_when_nearest_is_too_close_and_keeps_buffer_below_it():
    near = _stop("BUY", 3500.0, 0.0, [3490.0, 3497.0], [3520.0])
    far = _stop("BUY", 3500.0, 1.5, [3490.0, 3497.0], [3520.0])
    assert near["sl_distance"] < 4 and "MIN_DISTANCE" not in str(near.get("stop_selection_reason"))
    assert far["stop_selection_reason"] == "MIN_DISTANCE_EARLIER_CONFIRMED_SWING"
    assert far["sl_distance"] > 10.0            # stop sits BELOW the 3490 swing (not touching it)
    assert far["sl_distance"] == 10.0 + 0.4      # 0.10 x ATR buffer beyond the swing


def test_sell_is_the_mirror_of_buy():
    b = _stop("BUY", 3500.0, 1.5, [3490.0, 3497.0], [3520.0])
    s = _stop("SELL", 3500.0, 1.5, [3480.0], [3510.0, 3503.0])
    assert s["stop_selection_reason"] == b["stop_selection_reason"]
    assert s["sl_distance"] == b["sl_distance"]


def test_nearest_swing_kept_when_it_is_already_far_enough_or_no_earlier_one_exists():
    ok = _stop("BUY", 3500.0, 1.5, [3490.0], [3520.0])             # 10 away, >= 6 : unchanged
    assert "MIN_DISTANCE" not in str(ok.get("stop_selection_reason"))
    only_close = _stop("BUY", 3500.0, 1.5, [3497.0], [3520.0])      # nothing farther: keep nearest
    assert only_close["stop_valid"] and only_close["sl_distance"] < 4


# ---- loosened limits and hedge policy ----
def test_limits_are_loosened_but_impulse_unchanged():
    from core import settings as st
    assert st.MAX_OPEN_TRADES == 10
    assert st.PER_STRATEGY_MAX_OPEN_LIMITS["DAILY"] == 3
    assert st.PER_STRATEGY_MAX_OPEN_LIMITS["TSM"] == 3
    assert st.PER_STRATEGY_MAX_OPEN_LIMITS["FER3ON_PLUS4"] == 3
    assert st.PER_STRATEGY_MAX_OPEN_LIMITS["IMPULSE_RETEST"] == 1
    assert st.MAX_OPEN_PER_SYMBOL_DIRECTION >= st.MAX_OPEN_TRADES


def test_hedge_policy_allows_same_strategy_opposite_except_impulse(monkeypatch):
    from core import trade_executor as te
    mt5 = types.SimpleNamespace(
        ORDER_TYPE_BUY=0, ORDER_TYPE_SELL=1, POSITION_TYPE_BUY=0, POSITION_TYPE_SELL=1,
        ACCOUNT_MARGIN_MODE_RETAIL_HEDGING=2,
        account_info=lambda: types.SimpleNamespace(margin_mode=2),
        positions_get=lambda symbol=None: [types.SimpleNamespace(type=1, magic=7)])
    for strat, expected in (("DAILY", False), ("TSM", False), ("FER3ON_PLUS4", False), ("IMPULSE_RETEST", True)):
        monkeypatch.setattr(te, "strategy_from_magic", lambda m, default="UNKNOWN", s=strat: s)
        blocked, n = te._check_hedge_policy(mt5, "XAUUSD", 0, strat)
        assert blocked is expected and n == 1, strat
