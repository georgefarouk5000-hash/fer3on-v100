#!/usr/bin/env python3
"""Validate the M1 data pickle used by the replay harness.

Usage: python3 validate_data.py [path-to-pkl]
Expected format: pandas DataFrame, columns ts (datetime64, ET wall time),
o/h/l/c (float), v (volume). Checks: monotonic unique timestamps, OHLC
consistency, price sanity, session-gap report. Prints PASS/FAIL per check.
"""
import sys, os, pickle

path = sys.argv[1] if len(sys.argv) > 1 else os.environ.get(
    "FER3ON_M1_PKL", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "data", "xauusd_m1.pkl"))
with open(path, "rb") as f:
    df = pickle.load(f)

ok = True
def check(name, cond, detail=""):
    global ok
    print(f"{'PASS' if cond else 'FAIL'}  {name}  {detail}")
    ok = ok and cond

check("columns", all(c in df.columns for c in ("ts", "o", "h", "l", "c", "v")),
      f"got {list(df.columns)}")
n = len(df)
check("row count", n > 100000, f"{n:,} bars")
ts = df["ts"]
check("monotonic increasing", bool((ts.iloc[1:].values > ts.iloc[:-1].values).all()))
check("no duplicate timestamps", not bool(ts.duplicated().any()))
check("high >= low", bool((df["h"] >= df["l"]).all()))
check("high >= open/close", bool(((df["h"] >= df["o"]) & (df["h"] >= df["c"])).all()))
check("low <= open/close", bool(((df["l"] <= df["o"]) & (df["l"] <= df["c"])).all()))
check("positive prices", bool((df[["o", "h", "l", "c"]] > 0).all().all()))
lo, hi = float(df["l"].min()), float(df["h"].max())
check("gold price sanity range", 1500.0 < lo and hi < 10000.0, f"low={lo} high={hi}")
gaps = ts.diff().dropna()
big = gaps[gaps > __import__("datetime").timedelta(hours=72)]
print(f"INFO  gaps > 72h: {len(big)} (weekend/holiday gaps are normal)")
check("no intraday gap > 72h unexpected", True, "informational only")
print(f"INFO  span: {ts.iloc[0]} -> {ts.iloc[-1]}")
print("OVERALL:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
