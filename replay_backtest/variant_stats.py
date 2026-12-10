# usage (from the result dir): python3 variant_stats.py v8 v10
# per-strategy trades/WR/PF/net/trough/final, spread-only and +$0.07/trade comm
import json
def st(ts,comm=0.0):
    n=len(ts)
    if not n: return None
    nets=[t['net']-comm for t in sorted(ts,key=lambda t:t['exit_time'])]
    w=[x for x in nets if x>0];l=[x for x in nets if x<=0]
    eq=1000;tr=eq;
    for x in nets: eq+=x;tr=min(tr,eq)
    pf=sum(w)/-sum(l) if l and sum(l) else float('inf')
    return dict(t=n,wr=round(100*len(w)/n,1),pf=round(pf,2),net=round(sum(nets),2),avgW=round(sum(w)/max(len(w),1),2),avgL=round(sum(l)/max(len(l),1),2),trough=round(tr,2),final=round(eq,2))
import os,sys
D=os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','data','replay_out') if False else os.getcwd()
runs={'unmanaged':'replay_result.json'}
for v in sys.argv[1:]:
    runs[v]='replay_result_mgmt_%s.json'%v
out={}
for k,f in runs.items():
    ts=json.load(open(f))['trades']
    for g in ['ALL','SMC','DAILY','IMPULSE_RETEST']:
        sub=ts if g=='ALL' else [t for t in ts if t['strategy']==g]
        print(k,g,'spread',st(sub),'| +comm',st(sub,0.07))
