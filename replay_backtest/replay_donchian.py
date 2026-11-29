#!/usr/bin/env python3
"""Replay of core.donchian.signal on M1 history (research only, nothing live).
Signals come from the module (closed bars only). Fills: next M1 open +/- half spread,
SL/TP on M1 high/low, one position per stream. Writes streams + sizing tables."""
import sys, os, pickle, math
import numpy as np, pandas as pd
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from core.donchian.signal import donchian_signal, DEFAULT_STREAMS, lot_size, CONTRACT_OZ_PER_LOT

M1A = os.environ.get("M1_OLD", "/tmp/xau/m1_old.pkl"); M1B = os.environ.get("M1_NEW", "/tmp/xau/m1.pkl")
HALF = 0.15            # $0.30 round-trip spread, same as the main replay
a = pd.read_pickle(M1A); b = pd.read_pickle(M1B)
raw = pd.concat([a, b[a.columns]], ignore_index=True).drop_duplicates("ts").sort_values("ts")
raw["tb"] = raw["ts"] + pd.Timedelta(hours=7)      # same ET -> broker shift as the harness
M = raw.set_index("tb")[["o", "h", "l", "c"]].astype(float)
T = M.index.values.astype("datetime64[ns]"); O = M.o.values; H = M.h.values; L = M.l.values; C = M.c.values
RULE = {"H1": "1h", "H4": "4h", "D1": "1D"}
MAXHOLD = {"H1": 7200, "H4": 20000, "D1": 20000}

def bars(tf):
    d = M.resample(RULE[tf], label="left", closed="left").agg({"o": "first", "h": "max", "l": "min", "c": "last"}).dropna()
    per = pd.Timedelta(RULE[tf])
    recs = [{"time": t, "open": o, "high": h, "low": l, "close": c} for t, o, h, l, c in zip(d.index, d.o, d.h, d.l, d.c)]
    return recs, (d.index + per).values

def stream(tf, n):
    recs, close_t = bars(tf); out = []; free = np.datetime64("1970-01-01")
    for i in range(300, len(recs)):
        t = close_t[i]
        if t < free: continue
        sig = donchian_signal(recs[i - 299:i + 1], n)       # only closed bars passed
        if sig is None: continue
        d = 1 if sig["direction"] == "BUY" else -1; sld = sig["sl_dist"]
        j0 = np.searchsorted(T, t)
        if j0 >= len(T) - 2: continue
        ent = O[j0] + d * HALF; sl = ent - d * sld; tp = ent + d * (sig["tp_dist"]); j = min(j0 + MAXHOLD[tf], len(T) - 1)
        hh = H[j0:j + 1]; ll = L[j0:j + 1]
        if d == 1: hs = ll <= sl + HALF; ht = hh - HALF >= tp
        else: hs = hh >= sl - HALF; ht = ll + HALF <= tp
        ia = int(np.argmax(hs)) if hs.any() else 10**9; ib = int(np.argmax(ht)) if ht.any() else 10**9
        if ia == 10**9 and ib == 10**9: k = len(hh) - 1; ex = C[j0 + k] - d * HALF
        elif ia <= ib: k = ia; ex = sl
        else: k = ib; ex = tp
        out.append((T[j0], T[j0 + k], d * (ex - ent) / sld, sld, tf, n, d))
        free = T[j0 + k]
    return out

if __name__ == "__main__":
    st = {}
    for tf, n in DEFAULT_STREAMS:
        st[(tf, n)] = stream(tf, n)
        r = np.array([x[2] for x in st[(tf, n)]])
        print(f"{tf} don{n}: n={len(r)} E[R]={r.mean():+.3f} PF={r[r>0].sum()/-r[r<=0].sum():.2f} avgSL=${np.mean([x[3] for x in st[(tf,n)]]):.1f}", flush=True)
    pickle.dump(st, open("/tmp/xau/sig/donchian_module_streams.pkl", "wb"))
