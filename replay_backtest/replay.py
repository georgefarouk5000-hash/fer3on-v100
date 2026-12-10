#!/usr/bin/env python3
"""
FER3ON v100 faithful offline replay harness.
Drives the project's OWN decision code (main._build_live_snapshot /
_select_strategy_snapshot / _build_order_request / phase2 authority /
impulse_retest_strategy / structural_stop) on validated real XAUUSD M1 data.
Repo is not modified; main.py is imported from the repo root (parent
of this folder, or FER3ON_REPO). See README.md for data and usage.
"""
import sys, os, io, math, pickle, contextlib, bisect
from types import SimpleNamespace
from collections import Counter, defaultdict
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.environ.get("FER3ON_REPO") or os.path.dirname(HERE)
sys.path.insert(0, REPO)
os.chdir(REPO)  # modules read relative data/ paths; the copy's files are fine

M1_PKL = os.environ.get("FER3ON_M1_PKL", os.path.join(HERE, "data", "xauusd_m1.pkl"))
OUT_DIR = os.environ.get("FER3ON_REPLAY_OUT", os.path.join(HERE, "out"))
os.makedirs(OUT_DIR, exist_ok=True)

TZ_SHIFT = 7 * 3600          # ET wall (histdata) -> EET broker-server wall
SPREAD = 0.30                # $/oz round trip (retail standard account)
COMMISSION_RT = 0.0          # $/lot round trip variant (set for raw account)
LOT = 0.01
BALANCE = 1000.0
SYMBOL = "XAUUSD"
HALF = SPREAD / 2.0

# --- harness-only risk-ceiling gate -------------------------------------
# Mirrors the live refusal TRADE_RISK_LIMIT_BELOW_MIN_LOT raised inside
# core/risk_manager.py sizing: the smallest tradable volume (LOT) risks
# stop_distance * LOT * 100 dollars, and the trade is refused when that
# exceeds MAX_TRADE_RISK_PERCENT of the balance. Override the ceiling per
# run with FER3ON_MAX_TRADE_RISK_PCT (otherwise core/settings.py's 10.0).
import core.risk_limits as _rl  # noqa: E402
_pct_env = os.environ.get("FER3ON_MAX_TRADE_RISK_PCT")
if _pct_env not in (None, ""):
    _rl.MAX_TRADE_RISK_PERCENT = float(_pct_env)
RISK_GATE_STATS = {"blocked": 0, "blocked_usd": 0.0, "max_risk_usd": 0.0, "blocked_stops": [], "blocked_by_strategy": {}}

def _risk_gate(strategy, entry, sl):
    stop = abs(float(entry) - float(sl))
    risk = stop * LOT * 100.0
    limit = BALANCE * float(_rl.MAX_TRADE_RISK_PERCENT) / 100.0
    RISK_GATE_STATS["max_risk_usd"] = max(RISK_GATE_STATS["max_risk_usd"], risk)
    if risk > limit + 1e-9:
        RISK_GATE_STATS["blocked"] += 1
        RISK_GATE_STATS["blocked_usd"] += risk
        RISK_GATE_STATS["blocked_stops"].append(round(stop, 2))
        bs = RISK_GATE_STATS["blocked_by_strategy"]
        bs[strategy] = bs.get(strategy, 0) + 1
        skip_reasons[(strategy, "TRADE_RISK_LIMIT_BELOW_MIN_LOT")] += 1
        return False
    return True

def _append_open(pos):
    if pos is not None:
        OPEN.append(pos)

# ---------------------------------------------------------------- feed
def build_feed():
    with open(M1_PKL, "rb") as f:
        df = pickle.load(f)
    epochs = (df["ts"].astype("int64") // 10**9).to_numpy() + TZ_SHIFT
    o = df["o"].to_numpy(); h = df["h"].to_numpy()
    l = df["l"].to_numpy(); c = df["c"].to_numpy(); v = df["v"].to_numpy()
    feed = {}
    for tf, secs in [("M1",60),("M5",300),("M15",900),("H1",3600),("H4",14400),("D1",86400)]:
        if secs == 60:
            bars = [{"time": int(e), "open": float(oo), "high": float(hh),
                     "low": float(ll), "close": float(cc), "tick_volume": int(vv)}
                    for e, oo, hh, ll, cc, vv in zip(epochs, o, h, l, c, v)]
        else:
            groups = {}
            order = []
            for e, oo, hh, ll, cc, vv in zip(epochs, o, h, l, c, v):
                k = (int(e) // secs) * secs
                b = groups.get(k)
                if b is None:
                    b = {"time": k, "open": float(oo), "high": float(hh),
                         "low": float(ll), "close": float(cc), "tick_volume": int(vv)}
                    groups[k] = b; order.append(k)
                else:
                    b["high"] = max(b["high"], float(hh))
                    b["low"] = min(b["low"], float(ll))
                    b["close"] = float(cc)
                    b["tick_volume"] += int(vv)
            bars = [groups[k] for k in order]
        feed[tf] = bars
        feed[tf + "_starts"] = [b["time"] for b in bars]
    return feed

FEED = build_feed()
TF_MAP = {"M1":60, "M5":300, "M15":900, "H1":3600, "H4":14400, "D1":86400}

# ---------------------------------------------------------------- fake mt5
class FakeMT5:
    TIMEFRAME_M1="M1"; TIMEFRAME_M5="M5"; TIMEFRAME_M15="M15"
    TIMEFRAME_H1="H1"; TIMEFRAME_H4="H4"; TIMEFRAME_D1="D1"
    ORDER_TYPE_BUY=0; ORDER_TYPE_SELL=1
    ORDER_TYPE_BUY_LIMIT=2; ORDER_TYPE_SELL_LIMIT=3
    ORDER_TYPE_BUY_STOP=4; ORDER_TYPE_SELL_STOP=5
    POSITION_TYPE_BUY=0; POSITION_TYPE_SELL=1
    TRADE_ACTION_DEAL=1; TRADE_ACTION_PENDING=5; TRADE_ACTION_SLTP=6; TRADE_ACTION_REMOVE=8
    ORDER_TIME_GTC=0; ORDER_TIME_SPECIFIED=2; ORDER_FILLING_IOC=1; ORDER_FILLING_RETURN=2; ORDER_FILLING_FOK=0
    TRADE_RETCODE_DONE=10009
    def __init__(self):
        self.clock = 0
        self.positions = []   # replay open positions (SimpleNamespace)
        self.orders = []      # replay pending orders
    def initialize(self): return True
    def shutdown(self): return True
    def last_error(self): return (1, "Success")
    def terminal_info(self): return None
    def _forming_idx(self, tf):
        starts = FEED[tf + "_starts"]
        return bisect.bisect_right(starts, self.clock) - 1
    def price_now(self):
        i = self._forming_idx("M1")
        i = max(0, i - 1)  # last CLOSED m1 bar
        return FEED["M1"][i]["close"]
    def copy_rates_from_pos(self, symbol, tf, pos, count):
        if tf not in FEED: return None
        bars = FEED[tf]; fi = self._forming_idx(tf)
        if fi < 0: return None
        hi = fi - pos          # inclusive last index
        lo = hi - count + 1
        if hi < 0: return None
        out = []
        for i in range(max(0, lo), hi + 1):
            b = bars[i]
            if i == fi:  # forming bar: stub to current price, zero volume
                p = self.price_now()
                out.append({"time": b["time"], "open": p, "high": p,
                            "low": p, "close": p, "tick_volume": 0})
            else:
                assert b["time"] + TF_MAP[tf] <= self.clock, f"look-ahead bar served tf={tf} i={i}"
                out.append(b)
        return out
    def symbol_info_tick(self, symbol):
        p = self.price_now()
        return SimpleNamespace(ask=p + HALF, bid=p - HALF, last=p,
                               time=self.clock, time_msc=self.clock * 1000, volume=0)
    def symbol_info(self, symbol):
        return SimpleNamespace(point=0.01, digits=2, trade_stops_level=0,
                               volume_min=0.01, volume_step=0.01, volume_max=100.0)
    def account_info(self):
        return SimpleNamespace(balance=BALANCE, equity=BALANCE, margin=0.0,
                               margin_free=BALANCE, currency="USD", login=999999)
    def positions_get(self, symbol=None):
        return list(self.positions)
    def orders_get(self, symbol=None):
        return list(self.orders)

FAKE = FakeMT5()

# ---------------------------------------------------------------- import + patch
import main  # noqa: E402  (the copy's own decision code)

import core.mt5_compat as compat
compat.mt5 = FAKE
compat.MT5_AVAILABLE = True
for mod in list(sys.modules.values()):
    if mod is None: continue
    if getattr(mod, "mt5", None) is None or getattr(mod, "mt5", None) is not FAKE:
        if hasattr(mod, "mt5"):
            try: mod.mt5 = FAKE
            except Exception: pass
    if hasattr(mod, "MT5_AVAILABLE"):
        try: mod.MT5_AVAILABLE = True
        except Exception: pass
main.mt5 = FAKE
main.MT5_AVAILABLE = True

# --- documented neutral stubs (prevent look-ahead via 2026-11 file state) ---
main._refresh_mt5_utc_offset = lambda tick, now: 0
main._mt5_utc_offset_seconds = 0
main.is_news_active = lambda symbol: {
    "is_news": False, "impact": "NONE", "event": None, "minutes_to_event": 9999.0}
main.get_session_confidence = lambda hour: 50.0
main.get_master_score = lambda strategy="SMC", market_regime="RANGING", session="LONDON": {
    "master_score": 50.0, "history_score": 50.0, "memory_score": 50.0,
    "dna_score": 25.0, "knowledge_score": 50.0, "news_score": 50.0}

# --- replay-state-driven versions of runtime-state functions ---
REPLAY = {"last_open": {}, "closed": []}   # strategy -> epoch; closed trades
TRADE_COOLDOWN = main.TRADE_COOLDOWN

def replay_cooldown(strategy):
    last = REPLAY["last_open"].get(str(strategy or "").upper(), 0.0)
    return (FAKE.clock - last) < TRADE_COOLDOWN
main._cooldown_active_for = replay_cooldown

from core.settings import MAX_DAILY_LOSS_PERCENT
def replay_loss_limits(balance=None):
    bal = max(float(balance or BALANCE), 1.0)
    day_start = (FAKE.clock // 86400) * 86400
    week_start = day_start - 3 * 86400
    dl = sum(-t["net"] for t in REPLAY["closed"]
             if t["exit_time"] >= day_start and t["net"] < 0)
    wl = sum(-t["net"] for t in REPLAY["closed"]
             if t["exit_time"] >= week_start and t["net"] < 0)
    return {
        "daily_used": dl / bal * 100.0, "weekly_used": wl / bal * 100.0,
        "daily_limit": float(MAX_DAILY_LOSS_PERCENT), "weekly_limit": float(MAX_DAILY_LOSS_PERCENT) * 4.0 / 3.0,
        "daily_loss_usd": dl, "daily_loss_limit_usd": bal * float(MAX_DAILY_LOSS_PERCENT) / 100.0,
        "daily_remaining": 0.0, "weekly_remaining": 0.0,
        "consecutive_losses": 0, "source": "replay",
    }
main.get_loss_limits_status = replay_loss_limits

# ---------------------------------------------------------------- authority
from core.phase2_unified_authority import get_unified_authority
from core.fer3on_decision_authority import decision_to_runtime_format
AUTHORITY = get_unified_authority()
from core.sl_tp_finalizer import is_structural_stop  # noqa: E402

# ---------------------------------------------------------------- simulator
MAGIC = {"SMC": main.SMC_MAGIC, "DAILY": main.DAILY_MAGIC,
         "IMPULSE_RETEST": main.IMPULSE_RETEST_MAGIC}
trades = []          # closed trades
pendings = []        # open SMC limit orders
skip_reasons = Counter()
_ticket = [100000]

def open_position(strategy, signal, entry, sl, tp, decision_time, order_type):
    if not _risk_gate(strategy, entry, sl):
        return None
    _ticket[0] += 1
    pos = {
        "ticket": _ticket[0], "strategy": strategy, "signal": signal,
        "entry": entry, "sl": sl, "tp": tp, "open_time": decision_time,
        "order_type": order_type, "lot": LOT,
    }
    FAKE.positions.append(SimpleNamespace(
        ticket=pos["ticket"], magic=MAGIC[strategy],
        type=0 if signal == "BUY" else 1, sl=sl, tp=tp,
        price_open=entry, volume=LOT, symbol=SYMBOL))
    REPLAY["last_open"][strategy] = FAKE.clock
    return pos

OPEN = []  # position dicts parallel to FAKE.positions

def close_position(pos, exit_price, exit_time, reason):
    pts = (exit_price - pos["entry"]) if pos["signal"] == "BUY" else (pos["entry"] - exit_price)
    gross = pts * pos["lot"] * 100.0
    net = gross - SPREAD * pos["lot"] * 100.0 - COMMISSION_RT * pos["lot"]
    t = {**pos, "exit": exit_price, "exit_time": exit_time, "reason": reason,
         "gross": round(gross, 2), "net": round(net, 2),
         "win": net > 0}
    trades.append(t)
    REPLAY["closed"].append(t)
    OPEN.remove(pos)
    FAKE.positions = [p for p in FAKE.positions if p.ticket != pos["ticket"]]

def m1_bars_between(t0, t1):
    """Closed M1 bars with start >= t0 and end <= t1."""
    starts = FEED["M1_starts"]; bars = FEED["M1"]
    i0 = bisect.bisect_left(starts, t0)
    i1 = bisect.bisect_right(starts, t1 - 60)  # last bar starting <= t1-60
    return bars[i0:i1]

def manage_bar(pos, bar):
    """Return (exit_price, reason) or None. SL first on ambiguity (pessimistic)."""
    h, l = bar["high"], bar["low"]
    if pos["signal"] == "BUY":
        sl_hit, tp_hit = l <= pos["sl"], h >= pos["tp"]
        if sl_hit: return pos["sl"], "SL"
        if tp_hit: return pos["tp"], "TP"
    else:
        sl_hit, tp_hit = h >= pos["sl"], l <= pos["tp"]
        if sl_hit: return pos["sl"], "SL"
        if tp_hit: return pos["tp"], "TP"
    return None

def d1_trail(pos, clock):
    """DAILY strategy: trail SL to last closed D1 low/high (manage_daily_positions rule)."""
    if pos["strategy"] != "DAILY": return
    fi = FAKE._forming_idx("D1")
    if fi < 1: return
    closed = FEED["D1"][fi - 1]
    p = FAKE.price_now()
    if pos["signal"] == "BUY":
        new_sl = closed["low"]
        if new_sl > pos["sl"] and new_sl < p: pos["sl"] = new_sl
    else:
        new_sl = closed["high"]
        if new_sl < pos["sl"] and new_sl > p: pos["sl"] = new_sl

# ---------------------------------------------------------------- main loop
def run(start_epoch=None, end_epoch=None, logfile=os.path.join(OUT_DIR, "replay_stdout.log"),
        state=None, append_log=True):
    m5 = FEED["M5"]; starts = FEED["M5_starts"]
    i0 = bisect.bisect_left(starts, start_epoch or starts[0])
    i1 = bisect.bisect_left(starts, end_epoch or (starts[-1] + 300))
    log = open(logfile, "a" if append_log else "w", encoding="utf-8")
    if state is None:
        state = {"m15_seen": set(), "daily_d1_trail_mark": None, "seen_candidates": set()}
    m15_seen = state["m15_seen"]
    daily_d1_trail_mark = state["daily_d1_trail_mark"]
    seen_candidates = state["seen_candidates"]

    for i in range(i0, i1):
        bar = m5[i]
        clock = bar["time"] + 300          # decision instant = bar close
        FAKE.clock = clock

        # 1) fills / exits / cancels on M1 bars of this M5 window
        for mb in m1_bars_between(bar["time"], clock):
            for pos in list(OPEN):
                hit = manage_bar(pos, mb)
                if hit:
                    close_position(pos, hit[0], mb["time"] + 60, hit[1])
            for po in list(pendings):
                if mb["time"] >= po["expiry"]:
                    pendings.remove(po); continue
                if po["signal"] == "BUY":
                    if mb["high"] >= po["tp"]:  # ran to target without fill
                        pendings.remove(po); continue
                    if mb["low"] <= po["price"]:
                        fill = min(po["price"], mb["open"])
                        pendings.remove(po)
                        _append_open(open_position("SMC", "BUY", fill, po["sl"], po["tp"], mb["time"], "LIMIT"))
                else:
                    if mb["low"] <= po["tp"]:
                        pendings.remove(po); continue
                    if mb["high"] >= po["price"]:
                        fill = max(po["price"], mb["open"])
                        pendings.remove(po)
                        _append_open(open_position("SMC", "SELL", fill, po["sl"], po["tp"], mb["time"], "LIMIT"))

        # 2) DAILY trailing on each new closed D1
        fi = FAKE._forming_idx("D1")
        if fi >= 1 and FEED["D1"][fi - 1]["time"] != daily_d1_trail_mark:
            daily_d1_trail_mark = FEED["D1"][fi - 1]["time"]
            for pos in list(OPEN):
                d1_trail(pos, clock)

        # 3) SMC/DAILY snapshot via the real pipeline (quiet)
        with contextlib.redirect_stdout(log):
            snap = main._build_live_snapshot(SYMBOL)
            snap = main._select_strategy_snapshot(SYMBOL, snap)
        if not snap.get("ready"):
            skip_reasons[(snap.get("strategy", "?"), snap.get("reason", "?"))] += 1
        else:
            strategy = snap["strategy"]; signal = snap["signal"]
            dbt = str(snap.get("decision_bar_time"))
            if (strategy, signal, dbt) in seen_candidates:
                pass
            else:
                seen_candidates.add((strategy, signal, dbt))
                risk_hit = (
                    not snap["position_limits"].get("allowed", True)
                    or snap["loss_limits"].get("daily_used", 0) >= snap["loss_limits"].get("daily_limit", 0)
                    or snap["loss_limits"].get("weekly_used", 0) >= snap["loss_limits"].get("weekly_limit", 0)
                )
                with contextlib.redirect_stdout(log):
                    auth = AUTHORITY.decide_for_strategy(
                        strategy, snap,
                        risk_limits_hit=risk_hit,
                        cooldown_active=replay_cooldown(strategy),
                        daily_loss_capped=snap["loss_limits"].get("daily_used", 0) >= snap["loss_limits"].get("daily_limit", 0),
                        hour=datetime.fromtimestamp(clock, timezone.utc).hour,
                        minute=datetime.fromtimestamp(clock, timezone.utc).minute,
                    )
                    runtime = decision_to_runtime_format(auth)
                if not runtime.get("approved"):
                    skip_reasons[(strategy, "AUTHORITY:" + (getattr(auth, "hard_block_reason", None) or getattr(auth, "decision", "REJECT")))] += 1
                else:
                    tick = FAKE.symbol_info_tick(SYMBOL)
                    with contextlib.redirect_stdout(log):
                        req = main._build_order_request(
                            signal, LOT, snap["sl_dist"], snap["tp_dist"],
                            atr=snap["atr"], strategy=strategy, tick=tick,
                            structural_stop=is_structural_stop(snap.get("adaptive_sltp")),
                            market_regime=snap.get("market_regime"),
                            confidence=snap.get("confidence", 1.0),
                            limit_price=(snap.get("entry_price")
                                         if snap.get("entry_order_type") == "LIMIT" else None),
                        )
                    if req is None or req.get("error"):
                        skip_reasons[(strategy, "ORDER_REQUEST_REJECTED")] += 1
                    elif snap.get("entry_order_type") == "LIMIT":
                        pendings.append({
                            "price": req["price"], "sl": req["sl"], "tp": req["tp"],
                            "signal": signal, "expiry": clock + main.SMC_LIMIT_ORDER_EXPIRY_SECONDS,
                        })
                    else:
                        entry = float(tick.ask if signal == "BUY" else tick.bid)
                        _append_open(open_position(strategy, signal, entry,
                                                  req["sl"], req["tp"], clock, "MARKET"))

        # 4) IMPULSE_RETEST on each new closed M15 bar (real decision functions)
        fi15 = FAKE._forming_idx("M15")
        if fi15 >= 1:
            last_closed15 = FEED["M15"][fi15 - 1]
            if last_closed15["time"] not in m15_seen and fi15 - 1 >= 17:
                m15_seen.add(last_closed15["time"])
                m15_rates = FAKE.copy_rates_from_pos(SYMBOL, FAKE.TIMEFRAME_M15, 1, 120)
                if m15_rates and len(m15_rates) >= 18:
                    tick = FAKE.symbol_info_tick(SYMBOL)
                    from core.impulse_retest_strategy import build_impulse_retest_candidate
                    from core.structural_stop import latest_confirmed_m15_stop
                    from core.risk_manager import evaluate_position_limits
                    from core.atr_manager import calculate_atr
                    from dataclasses import replace as dc_replace
                    cand, reason = build_impulse_retest_candidate(
                        m15_rates, buy_entry=float(tick.ask), sell_entry=float(tick.bid))
                    if cand is None:
                        skip_reasons[("IMPULSE_RETEST", reason)] += 1
                    else:
                        h1_rates = FAKE.copy_rates_from_pos(SYMBOL, FAKE.TIMEFRAME_H1, 1, 120)
                        stop_plan = latest_confirmed_m15_stop(
                            h1_rates, signal=cand.signal,
                            entry_price=cand.entry_price,
                            atr=float(calculate_atr(h1_rates) or 0.0))
                        if stop_plan is None:
                            skip_reasons[("IMPULSE_RETEST", "NO_CONFIRMED_H1_STRUCTURAL_STOP")] += 1
                        elif replay_cooldown("IMPULSE_RETEST"):
                            skip_reasons[("IMPULSE_RETEST", "STRATEGY_COOLDOWN")] += 1
                        else:
                            risk_distance = abs(cand.entry_price - stop_plan.stop_price)
                            target = (cand.entry_price + cand.reward_risk * risk_distance
                                      if cand.signal == "BUY"
                                      else cand.entry_price - cand.reward_risk * risk_distance)
                            cand = dc_replace(
                                cand, stop_price=stop_plan.stop_price,
                                target_price=target, risk_distance=risk_distance,
                                reward_distance=abs(target - cand.entry_price))
                            same = sum(1 for p in OPEN if p["strategy"] == "IMPULSE_RETEST")
                            lim = evaluate_position_limits(
                                strategy="IMPULSE_RETEST",
                                current_positions=same, total_positions=len(OPEN))
                            if not lim["allowed"]:
                                skip_reasons[("IMPULSE_RETEST", lim["reason"])] += 1
                            else:
                                _append_open(open_position(
                                    "IMPULSE_RETEST", cand.signal, cand.entry_price,
                                    cand.stop_price, cand.target_price, clock, "MARKET"))
    log.close()
    return trades

if __name__ == "__main__":
    t0 = datetime.now()
    run()
    print(f"done in {datetime.now()-t0} | trades={len(trades)}")
    for st in ("SMC", "DAILY", "IMPULSE_RETEST"):
        tt = [t for t in trades if t["strategy"] == st]
        print(st, len(tt), "wins", sum(1 for x in tt if x["win"]))
    print("top skip reasons:")
    for (st, r), n in skip_reasons.most_common(15):
        print(f"  {st:15s} {r}: {n}")
