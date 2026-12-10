#!/usr/bin/env python3
"""
FER3ON v100 faithful offline replay harness - TRADE MANAGEMENT variant.
Identical to replay.py (same entry pipeline, same data, same costs, same
stubs) EXCEPT that the live bot's own open-position management now runs on
every closed M1 bar, driven through the real modules against FakeMT5:
  - core.position_trailing.update_position_trailing  (Stage1 break-even @ +1R
    with BREAK_EVEN_BUFFER, Stage2 ATR trailing with per-strategy settings,
    DAILY swing-distance floor via _daily_swing_distance)
  - execution.tp_monitor.process_tp_ladders          (real multi-TP ladder,
    registered at open via execution.multi_tp.compute_tp_prices exactly as
    core/trade_executor.py does, mtf_mode="ALIGNED" = the trailing default)
  - manage_daily_positions equivalent (d1_trail) kept, as in live.
Replay-environment flags only (not code changes): settings.TRADING_ENABLED=True
(live runs with FER3ON_TRADING_ENABLED=true; default False would block all
management order_send calls offline).
No look-ahead: management sees only FakeMT5 state at clock = M1 bar close;
FakeMT5's closed-bar assert is unchanged and active.
IMPULSE_RETEST signal logic untouched; it gets only what live gives it:
break-even + ATR trailing (no TP ladder profile exists for it in settings).
"""
import sys, os, contextlib, bisect
from types import SimpleNamespace
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import replay
from replay import (FEED, FAKE, main, OPEN, pendings, trades, skip_reasons,
                    REPLAY, MAGIC, SYMBOL, LOT, SPREAD, COMMISSION_RT, BALANCE,
                    AUTHORITY, decision_to_runtime_format, replay_cooldown,
                    m1_bars_between, manage_bar, d1_trail)

import os, core.settings as _settings
_settings.TRADING_ENABLED = True   # replay-env flag: live runs with trading on

# ---- variant selection (harness-only experiments; repo untouched) ----
# full = ladder + BE + trailing (the managed baseline)
# v1   = no TP ladder (BE + trailing)
# v2   = no ladder, no BE (trailing only)
# v3   = ladder + BE, no trailing
# v4   = ladder as designed: fractional partials, no volume-step degeneracy
VARIANT = os.environ.get("FER3ON_VARIANT", "full")
if VARIANT in ("v1", "v2"):
    _settings.MULTI_TP_ENABLED = False
    if "execution.multi_tp" in sys.modules:
        sys.modules["execution.multi_tp"].MULTI_TP_ENABLED = False
if VARIANT == "v2":
    _settings.BREAK_EVEN_ENABLED = False
    if "core.position_trailing" in sys.modules:
        sys.modules["core.position_trailing"].BREAK_EVEN_ENABLED = False

# v9 = per-strategy MIX: SMC BE@1R + trail x2; DAILY BE@2R + trail x2;
#      IMPULSE_RETEST BE@1R, NO trailing (distance inflated so Stage 2 never
#      moves the SL). NOT expressible in current settings (BREAK_EVEN_R1 is
#      global) - harness-only hypothetical.
MIX_CFG = {"SMC": {"be_r1": 1.0, "trail": True},
           "DAILY": {"be_r1": 2.0, "trail": True},
           "IMPULSE_RETEST": {"be_r1": 1.0, "trail": False}}

def mix_trailing(symbol, atr):
    import core.position_trailing as pt
    from core.trade_identity import strategy_from_magic
    allpos = FAKE.positions
    groups = {}
    for p in allpos:
        groups.setdefault(strategy_from_magic(p.magic, default="SMC"), []).append(p)
    for strat, cfg in MIX_CFG.items():
        if VARIANT == "v10" and strat == "IMPULSE_RETEST":
            continue  # v10: IMPULSE unmanaged (no BE, no trail)
        poslist = groups.get(strat)
        if not poslist:
            continue
        pt.BREAK_EVEN_R1 = cfg["be_r1"]
        if cfg["trail"]:
            pt.TRAILING_BASE_ATR_MULT = {"SMC": 3.0, "DAILY": 4.0, "TSM": 3.0}
            pt.ATR_TRAIL_MULT = 2.0
            pt.MAX_SL_DISTANCE_DOLLARS = 15
        else:
            pt.ATR_TRAIL_MULT = 1e9
            pt.MAX_SL_DISTANCE_DOLLARS = 1e9
        FAKE.positions = poslist
        pt.update_position_trailing(symbol, atr)
    FAKE.positions = allpos

# v6 = BE trigger at +2R (instead of +1R), trailing as-is
# v7 = BE as-is, trailing ATR multiples doubled (SMC 3.0, DAILY 4.0, fallback 2.0)
# v8 = both loosened
if VARIANT in ("v6", "v8"):
    _settings.BREAK_EVEN_R1 = 2.0
if VARIANT in ("v7", "v8"):
    _settings.TRAILING_BASE_ATR_MULT = {"SMC": 3.0, "DAILY": 4.0, "TSM": 3.0}
    _settings.ATR_TRAIL_MULT = 2.0

from execution.multi_tp import (compute_tp_prices, register_tp_ladder,
                                get_registered_ladder, next_pending_target,
                                forget_ticket)
import execution.multi_tp as _multi_tp
from core.position_trailing import update_position_trailing
from execution.tp_monitor import process_tp_ladders
from core.atr_manager import calculate_atr
import execution.tp_monitor as _tpmod

if VARIANT == "v4":
    # ladder as designed: exact fractional partials, no 0.01-step round-up
    _tpmod._round_volume = lambda symbol, vol: round(float(vol), 8)

mgmt_errors = []

# ---------------------------------------------------------------- helpers
def pos_dict_by_ticket(ticket):
    for d in OPEN:
        if d["ticket"] == ticket:
            return d
    return None

# ---------------------------------------------------------------- fake order_send
def fake_order_send(req):
    action = req.get("action")
    if action == FAKE.TRADE_ACTION_SLTP:
        t = req.get("position")
        new_sl = float(req.get("sl", 0.0) or 0.0)
        new_tp = float(req.get("tp", 0.0) or 0.0)
        for p in FAKE.positions:
            if p.ticket == t:
                p.sl, p.tp = new_sl, new_tp
        d = pos_dict_by_ticket(t)
        if d is not None:
            d["sl"], d["tp"] = new_sl, new_tp
        return SimpleNamespace(retcode=FAKE.TRADE_RETCODE_DONE, order=t)
    if action == FAKE.TRADE_ACTION_DEAL and "position" in req:
        t = req["position"]
        d = pos_dict_by_ticket(t)
        if d is None:
            return SimpleNamespace(retcode=10004, order=0)
        vol = float(req.get("volume", 0.0) or 0.0)
        # fill at the ladder level being closed (touched target), the same
        # "level price + flat spread cost" convention as every other exit
        label, level_price = None, None
        ladder = get_registered_ladder(t)
        if ladder:
            lvl = next_pending_target(ladder.get("levels", []),
                                      ladder.get("closed_labels", []))
            if lvl:
                label, level_price = lvl["label"], float(lvl["price"])
        fill = level_price if level_price else FAKE.price_now()
        remaining = d["lot"] - d.get("closed_vol", 0.0)
        cv = min(vol, remaining)
        if cv <= 0:
            return SimpleNamespace(retcode=FAKE.TRADE_RETCODE_DONE, order=t)
        pts = (fill - d["entry"]) if d["signal"] == "BUY" else (d["entry"] - fill)
        gross = pts * cv * 100.0
        net = gross - SPREAD * cv * 100.0 - COMMISSION_RT * cv
        d.setdefault("partials", []).append(
            {"label": label or "DEAL", "vol": cv, "price": fill,
             "time": FAKE.clock, "gross": round(gross, 2), "net": round(net, 2)})
        d["closed_vol"] = d.get("closed_vol", 0.0) + cv
        d["realized_net"] = d.get("realized_net", 0.0) + net
        d["realized_gross"] = d.get("realized_gross", 0.0) + gross
        for p in FAKE.positions:
            if p.ticket == t:
                p.volume = remaining - cv
        if cv >= remaining - 1e-12:
            close_position(d, fill, FAKE.clock, label or "DEAL")
        return SimpleNamespace(retcode=FAKE.TRADE_RETCODE_DONE, order=t)
    return SimpleNamespace(retcode=10004, order=0)

FAKE.order_send = fake_order_send

# ---------------------------------------------------------------- open/close with management bookkeeping
_orig_open = replay.open_position

def open_position(strategy, signal, entry, sl, tp, decision_time, order_type):
    pos = _orig_open(strategy, signal, entry, sl, tp, decision_time, order_type)
    if pos is None:
        return None
    # exactly what core/trade_executor.py does after a fill: build + register
    # the TP ladder (IMPULSE_RETEST has no profile -> disabled, as live).
    sl_dist = abs(entry - sl)
    tp_dist = abs(tp - entry) if tp and tp > 0 else None
    lad = compute_tp_prices(entry_price=entry, sl_distance=sl_dist,
                            direction=signal, strategy=strategy,
                            mtf_mode="ALIGNED", point=0.01,
                            max_tp_distance=tp_dist)
    if lad.get("enabled"):
        register_tp_ladder(pos["ticket"], {**lad, "base_volume": pos["lot"]})
    return pos

def close_position(pos, exit_price, exit_time, reason):
    remaining = pos["lot"] - pos.get("closed_vol", 0.0)
    pts = ((exit_price - pos["entry"]) if pos["signal"] == "BUY"
           else (pos["entry"] - exit_price))
    gross = pts * remaining * 100.0
    net = gross - SPREAD * remaining * 100.0 - COMMISSION_RT * remaining
    labels = [p["label"] for p in pos.get("partials", [])]
    if not labels or labels[-1] != reason:
        labels.append(reason)
    total_gross = pos.get("realized_gross", 0.0) + gross
    total_net = pos.get("realized_net", 0.0) + net
    t = {"ticket": pos["ticket"], "strategy": pos["strategy"],
         "signal": pos["signal"], "entry": pos["entry"], "sl": pos["sl"],
         "tp": pos["tp"], "open_time": pos["open_time"],
         "order_type": pos["order_type"], "lot": pos["lot"],
         "exit": exit_price, "exit_time": exit_time,
         "reason": ">".join(labels),
         "gross": round(total_gross, 2), "net": round(total_net, 2),
         "win": total_net > 0}
    if pos.get("partials"):
        t["partials"] = pos["partials"]
    trades.append(t)
    REPLAY["closed"].append(t)
    OPEN.remove(pos)
    FAKE.positions = [p for p in FAKE.positions if p.ticket != pos["ticket"]]
    forget_ticket(pos["ticket"])

# ---------------------------------------------------------------- management cycle
def run_management(atr, log):
    with contextlib.redirect_stdout(log):
        if VARIANT in ("v9", "v10"):
            try:
                mix_trailing(SYMBOL, atr)
            except Exception as e:
                mgmt_errors.append(("TRAIL", repr(e)))
        elif VARIANT != "v3":
            try:
                update_position_trailing(SYMBOL, atr)
            except Exception as e:
                mgmt_errors.append(("TRAIL", repr(e)))
        try:
            process_tp_ladders(SYMBOL)
        except Exception as e:
            mgmt_errors.append(("TP", repr(e)))

# ---------------------------------------------------------------- main loop (copy of replay.run with the management hook)
def run(start_epoch=None, end_epoch=None, logfile=os.path.join(replay.OUT_DIR, "replay_mgmt_stdout.log"),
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

        # management ATR for this window: M5 ATR via the repo's own function,
        # same source as snapshot['management_atr'] in main._build_live_snapshot
        m5r = FAKE.copy_rates_from_pos(SYMBOL, FAKE.TIMEFRAME_M5, 1, 20)
        atr_m = float(calculate_atr(m5r) or 0.0) if m5r else 0.0

        # 1) fills / exits / cancels on M1 bars of this M5 window,
        #    then the real management cycle at each closed M1 bar
        for mb in m1_bars_between(bar["time"], clock):
            for pos in list(OPEN):
                hit = manage_bar(pos, mb)
                if hit:
                    close_position(pos, hit[0], mb["time"] + 60, hit[1])
            for po in list(pendings):
                if mb["time"] >= po["expiry"]:
                    pendings.remove(po); continue
                if po["signal"] == "BUY":
                    if mb["high"] >= po["tp"]:
                        pendings.remove(po); continue
                    if mb["low"] <= po["price"]:
                        fill = min(po["price"], mb["open"])
                        pendings.remove(po)
                        replay._append_open(open_position("SMC", "BUY", fill, po["sl"], po["tp"], mb["time"], "LIMIT"))
                else:
                    if mb["low"] <= po["tp"]:
                        pendings.remove(po); continue
                    if mb["high"] >= po["price"]:
                        fill = max(po["price"], mb["open"])
                        pendings.remove(po)
                        replay._append_open(open_position("SMC", "SELL", fill, po["sl"], po["tp"], mb["time"], "LIMIT"))
            FAKE.clock = mb["time"] + 60   # management instant = this M1 close
            run_management(atr_m, log)
        FAKE.clock = clock

        # 2) DAILY trailing on each new closed D1
        fi = FAKE._forming_idx("D1")
        if fi >= 1 and FEED["D1"][fi - 1]["time"] != daily_d1_trail_mark:
            daily_d1_trail_mark = FEED["D1"][fi - 1]["time"]
            for pos in list(OPEN):
                d1_trail(pos, clock)

        # 3) SMC/DAILY snapshot via the real pipeline (quiet) - unchanged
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
                            structural_stop=replay.is_structural_stop(snap.get("adaptive_sltp")),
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
                        replay._append_open(open_position(strategy, signal, entry,
                                                  req["sl"], req["tp"], clock, "MARKET"))

        # 4) IMPULSE_RETEST on each new closed M15 bar - unchanged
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
                            skip_reasons[("IMPULSE_RETEST", "NO_CONFIRMED_M15_STRUCTURAL_STOP")] += 1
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
                                replay._append_open(open_position(
                                    "IMPULSE_RETEST", cand.signal, cand.entry_price,
                                    cand.stop_price, cand.target_price, clock, "MARKET"))
    log.close()
    return trades
