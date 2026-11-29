import math
import random
import types

from core.donchian import runtime
from core.donchian.signal import adx_values, d1_adx_rising


def _bars(n=300, seed=3, drift=0.0):
    rnd = random.Random(seed)
    px, out = 2000.0, []
    for _ in range(n):
        o = px
        c = o + drift + rnd.uniform(-15, 15)
        out.append({"high": max(o, c) + rnd.uniform(0, 6), "low": min(o, c) - rnd.uniform(0, 6), "close": c})
        px = c
    return out


def _ref_adx(bars, n=14):
    """Independent straight-line re-implementation of the replay test maths."""
    h = [b["high"] for b in bars]; l = [b["low"] for b in bars]; c = [b["close"] for b in bars]
    N = len(bars)
    pdm = [0.0] * N; mdm = [0.0] * N; tr = [h[0] - l[0]] + [0.0] * (N - 1)
    for i in range(1, N):
        up, dn = h[i] - h[i - 1], l[i - 1] - l[i]
        pdm[i] = up if up > dn and up > 0 else 0.0
        mdm[i] = dn if dn > up and dn > 0 else 0.0
        tr[i] = max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
    def w(x):
        o = [math.nan] * N; o[n] = sum(x[1:n + 1])
        for i in range(n + 1, N):
            o[i] = o[i - 1] - o[i - 1] / n + x[i]
        return o
    a, p, m = w(tr), w(pdm), w(mdm)
    dx = [math.nan] * N
    for i in range(n, N):
        pi, mi = 100 * p[i] / a[i], 100 * m[i] / a[i]
        dx[i] = 100 * abs(pi - mi) / (pi + mi)
    adx = [math.nan] * N
    adx[2 * n - 1] = sum(dx[n:2 * n]) / n
    for i in range(2 * n, N):
        adx[i] = (adx[i - 1] * (n - 1) + dx[i]) / n
    return adx


def test_adx_matches_reference_maths():
    bars = _bars()
    mine, ref = adx_values(bars), _ref_adx(bars)
    assert all(abs(a - b) < 1e-9 for a, b in zip(mine[40:], ref[40:]))
    assert 0 < mine[-1] < 100


def test_rising_flag_is_direction_blind_and_uses_last_two_closed_bars():
    bars = _bars()
    adx = adx_values(bars)
    assert d1_adx_rising(bars) == (adx[-1] > adx[-2])
    mirrored = [{"high": 4000 - b["low"], "low": 4000 - b["high"], "close": 4000 - b["close"]} for b in bars]
    # mirroring price (BUY <-> SELL) must not change the gate: symmetric
    assert d1_adx_rising(mirrored) == d1_adx_rising(bars)


def test_not_enough_history_fails_closed():
    assert d1_adx_rising(_bars(30)) is None
    assert d1_adx_rising(None) is None


class _FakeMt5:
    TIMEFRAME_H1, TIMEFRAME_D1 = 1, 2
    def __init__(self, h1, d1):
        self.h1, self.d1, self.sent = h1, d1, False
    def copy_rates_from_pos(self, sym, tf, pos, cnt):
        return self.h1 if tf == self.TIMEFRAME_H1 else self.d1
    def positions_get(self, symbol=None): return []
    def order_send(self, req): self.sent = True


def _rate_rows(bars):
    return [{"time": 1000 + i * 3600, "high": b["high"], "low": b["low"], "close": b["close"]} for i, b in enumerate(bars)]


def test_runtime_skips_when_d1_adx_not_rising_and_fails_closed_without_d1(monkeypatch):
    runtime._last_bar_time = None
    # H1 series ending in a breakout above the 20-bar channel
    h1 = [{"high": 2000 + i * 0.0, "low": 1990.0, "close": 1995.0} for i in range(120)]
    h1[-1] = {"high": 2030.0, "low": 1995.0, "close": 2029.0}
    h1 = _rate_rows(h1)
    d1 = _bars()
    assert d1_adx_rising(d1) is not None
    flag = d1_adx_rising(d1)
    logs = []
    monkeypatch.setattr(runtime, "_log", lambda ev, **kw: logs.append((ev, kw.get("reason"))))
    mt5 = _FakeMt5(h1, _rate_rows(d1))
    runtime.run_donchian("XAUUSD", mt5, {"enabled": True, "magic": 1, "risk_pct": 5}, lambda: 1000.0)
    if not flag:
        assert ("SKIP", "D1_ADX_NOT_RISING") in logs
    else:
        assert ("SKIP", "D1_ADX_NOT_RISING") not in logs
    runtime._last_bar_time = None
    logs.clear()
    runtime.run_donchian("XAUUSD", _FakeMt5(h1, None), {"enabled": True, "magic": 1, "risk_pct": 5}, lambda: 1000.0)
    assert ("BLOCKED", "D1_ADX_UNAVAILABLE_FAIL_CLOSED") in logs


def test_runtime_gate_both_branches(monkeypatch):
    h1 = [{"high": 2000.0, "low": 1990.0, "close": 1995.0} for _ in range(120)]
    h1[-1] = {"high": 2030.0, "low": 1995.0, "close": 2029.0}
    h1 = _rate_rows(h1)
    d1 = _rate_rows(_bars())
    for value, expected in ((False, ("SKIP", "D1_ADX_NOT_RISING")), (None, ("BLOCKED", "D1_ADX_UNAVAILABLE_FAIL_CLOSED"))):
        runtime._last_bar_time = None
        logs = []
        monkeypatch.setattr(runtime, "_log", lambda ev, _l=logs, **kw: _l.append((ev, kw.get("reason"))))
        monkeypatch.setattr(runtime, "d1_adx_rising", lambda _b, v=value: v)
        mt5 = _FakeMt5(h1, d1)
        assert runtime.run_donchian("XAUUSD", mt5, {"enabled": True, "magic": 1, "risk_pct": 5}, lambda: 1000.0) is None
        assert expected in logs and not mt5.sent
    # rising: gate passes (later checks may still block, but never with the ADX reasons)
    runtime._last_bar_time = None
    logs = []
    monkeypatch.setattr(runtime, "_log", lambda ev, **kw: logs.append((ev, kw.get("reason"))))
    monkeypatch.setattr(runtime, "d1_adx_rising", lambda _b: True)
    runtime.run_donchian("XAUUSD", _FakeMt5(h1, d1), {"enabled": True, "magic": 1, "risk_pct": 5}, lambda: 1000.0)
    assert not any(r in ("D1_ADX_NOT_RISING", "D1_ADX_UNAVAILABLE_FAIL_CLOSED") for _, r in logs)
