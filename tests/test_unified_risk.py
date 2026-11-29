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


def test_structure_stop_timeframe_is_one_setting_default_m15():
    import main
    from core import settings as st
    original = main.mt5
    main.mt5 = types.SimpleNamespace(TIMEFRAME_M15=15, TIMEFRAME_H1=16385, TIMEFRAME_M5=5)
    try:
        assert st.STRUCTURE_STOP_TIMEFRAME == "M15"
        assert main._structure_stop_timeframe() == ("M15", 15)
        st.STRUCTURE_STOP_TIMEFRAME = "H1"
        assert main._structure_stop_timeframe() == ("H1", 16385)
        st.STRUCTURE_STOP_TIMEFRAME = "nonsense"
        assert main._structure_stop_timeframe() == ("M15", 15)
    finally:
        st.STRUCTURE_STOP_TIMEFRAME = "M15"
        main.mt5 = original
