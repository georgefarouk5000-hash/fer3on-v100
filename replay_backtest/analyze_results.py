#!/usr/bin/env python3
"""Compare replay run results (JSON files written by run_chunk*.py into out/).

Usage: python3 analyze_results.py [out_dir]
Prints per-run and per-strategy stats: trades, WR, PF, net, avg win/loss,
running-equity trough and final equity (equity starts at $1000, fixed 0.01 lot).
"""
import sys, os, json

OUT = sys.argv[1] if len(sys.argv) > 1 else os.environ.get(
    "FER3ON_REPLAY_OUT", os.path.join(os.path.dirname(os.path.abspath(__file__)), "out"))

def stats(ts, comm=0.0):
    if not ts:
        return None
    nets = [t["net"] - comm for t in ts]
    wins = [n for n in nets if n > 0]
    losses = [n for n in nets if n <= 0]
    gw = sum(wins); gl = -sum(losses)
    eq = 1000.0; peak = eq; trough = eq
    for n in nets:
        eq += n
        peak = max(peak, eq)
        trough = min(trough, eq)
    return dict(t=len(ts), wr=round(100 * len(wins) / len(ts), 1),
                pf=round(gw / gl, 2) if gl > 0 else 999,
                net=round(sum(nets), 2),
                avgW=round(gw / len(wins), 2) if wins else 0,
                avgL=round(-gl / len(losses), 2) if losses else 0,
                trough=round(trough, 2), final=round(eq, 2))

def row(tag, s):
    print(f"  {tag:<28} t={s['t']:<5} WR={s['wr']:<5}% PF={s['pf']:<6} "
          f"net=${s['net']:<9} avgW=${s['avgW']:<7} avgL=${s['avgL']:<8} "
          f"trough=${s['trough']:<8} final=${s['final']}")

runs = sorted(f for f in os.listdir(OUT)
              if f.startswith("replay_result") and f.endswith(".json"))
for f in runs:
    trades = json.load(open(os.path.join(OUT, f)))["trades"]
    trades.sort(key=lambda t: t["exit_time"])
    print(f"== {f} ==")
    row("ALL", stats(trades))
    for st in ("SMC", "DAILY", "IMPULSE_RETEST"):
        row(st, stats([t for t in trades if t["strategy"] == st]))
    row("ALL (+$7/lot RT comm)", stats(trades, 0.07))
    print()
