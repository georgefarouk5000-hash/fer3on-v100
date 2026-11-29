import pickle, sys, numpy as np
sys.path.insert(0, "..")
from core.donchian.signal import lot_size
st = pickle.load(open("/tmp/xau/sig/donchian_module_streams.pkl", "rb"))
def pool(keys, longonly):
    return sorted([(x[0], x[1], x[2], x[3]) for k in keys for x in st[k] if (x[6] == 1 or not longonly)], key=lambda z: z[0])
def run(tr, f, nstreams, rounded, start=1000.0):
    bal = start; peak = start; mdd = 0; pend = []; forced = 0; n = 0
    def settle(upto):
        nonlocal bal, peak, mdd, pend
        pend.sort(key=lambda z: z[0]); keep = []
        for x, pnl in pend:
            if x <= upto: bal += pnl; peak = max(peak, bal); mdd = max(mdd, (peak - bal) / peak)
            else: keep.append((x, pnl))
        pend = keep
    for e, x, r, sld in tr:
        settle(e)
        if bal <= 50: continue
        if rounded:
            lot = lot_size(bal, f * 100, nstreams, sld)
            if lot * sld * 100 > bal * f / nstreams * 1.001: forced += 1
            pnl = r * sld * lot * 100
        else:
            pnl = bal * f / nstreams * r
        pend.append((x, pnl)); n += 1
    settle(np.datetime64("2100-01-01"))
    return bal, mdd, forced, n
def years(tr):
    d = {}
    for z in tr: d.setdefault(int(str(z[0])[:4]), []).append(z)
    return d
def report(tag, keys, longonly):
    tr = pool(keys, longonly); R = np.array([z[2] for z in tr]); n = len(R); se = R.std() / np.sqrt(n)
    Y = years(tr)
    print(f"\n## {tag}: n={n} E[R]={R.mean():+.3f} (95% CI {R.mean()-1.96*se:+.3f}..{R.mean()+1.96*se:+.3f}) PF={R[R>0].sum()/-R[R<=0].sum():.2f}")
    print("   E[R]/yr:", {y: round(float(np.mean([z[2] for z in v])), 2) for y, v in sorted(Y.items())}, "n/yr:", {y: len(v) for y, v in sorted(Y.items())})
    for f in (0.01, 0.02, 0.05, 0.10):
        for rounded in (False, True):
            rows = [run(v, f, len(keys), rounded) for y, v in sorted(Y.items())]
            pdy = [(b - 1000) / 365 for b, _, _, _ in rows]; md = [m for _, m, _, _ in rows]
            forced = sum(r[2] for r in rows); tot = sum(r[3] for r in rows)
            print(f"   total risk {f*100:>4.0f}% {'min-lot rounded' if rounded else 'ideal fractional':<16} mean $/day {np.mean(pdy):6.2f} worst yr {min(pdy):6.2f} | worst-yr MDD {max(md)*100:3.0f}% mean MDD {np.mean(md)*100:3.0f}% | +yrs {sum(p>0 for p in pdy)}/{len(pdy)}" + (f" | trades forced above target risk {forced}/{tot}" if rounded else ""))
ALL = list(st.keys())
report("BOTH directions, 8 streams (module as built)", ALL, False)
report("LONG-ONLY, 8 streams", ALL, True)
report("LONG-ONLY, H4 20/40 + D1 20 (3 streams)", [("H4", 20), ("H4", 40), ("D1", 20)], True)
report("LONG-ONLY, H1 20 only (1 stream)", [("H1", 20)], True)
report("LONG-ONLY, H4 40 only", [("H4", 40)], True)
# buy & hold reference, per year at 1 oz-equivalent unlevered return
import pandas as pd
a = pd.read_pickle("/tmp/xau/m1_old.pkl"); b = pd.read_pickle("/tmp/xau/m1.pkl")
raw = pd.concat([a, b[a.columns]]).drop_duplicates("ts").sort_values("ts").set_index("ts")["c"]
yr = raw.groupby(raw.index.year).agg(["first", "last"]); print("\nGold buy&hold by year (% change):", {int(y): round(100 * (r["last"] / r["first"] - 1)) for y, r in yr.iterrows()})
