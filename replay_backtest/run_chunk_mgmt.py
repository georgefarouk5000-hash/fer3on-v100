import sys, json, pickle, time, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
VARIANT = os.environ.get("FER3ON_VARIANT", "full")
import replay
import replay_mgmt as rm

STATE = os.path.join(replay.OUT_DIR, f"replay_state_mgmt_{VARIANT}.pkl")
RESULT = os.path.join(replay.OUT_DIR, f"replay_result_mgmt_{VARIANT}.json")
chunk_idx = int(sys.argv[1]); n_chunks = int(sys.argv[2])
starts = replay.FEED["M5_starts"]
total = len(starts)
per = total // n_chunks + 1
i0, i1 = chunk_idx * per, min(total, (chunk_idx + 1) * per)
if i0 >= total:
    print("nothing to do"); sys.exit(0)

if os.path.exists(STATE):
    with open(STATE, "rb") as f:
        st = pickle.load(f)
    replay.OPEN.extend(st["OPEN"])
    replay.FAKE.positions.extend(st["positions"])
    replay.pendings.extend(st["pendings"])
    replay.REPLAY["last_open"].update(st["last_open"])
    replay.REPLAY["closed"].extend(st["closed"])
    replay.trades.extend(st["trades"])
    replay.skip_reasons.update(st["skip_reasons"])
    replay._ticket[0] = st["ticket"]
    rm._multi_tp._TP_LADDER_REGISTRY.update(st["ladder_registry"])
    state = st["state"]
else:
    state = None

t0 = time.time()
rm.run(start_epoch=starts[i0], end_epoch=starts[i1 - 1] + 300, state=state)
dt = time.time() - t0

with open(STATE, "wb") as f:
    pickle.dump({
        "OPEN": replay.OPEN, "positions": replay.FAKE.positions,
        "pendings": replay.pendings, "last_open": replay.REPLAY["last_open"],
        "closed": replay.REPLAY["closed"], "trades": replay.trades,
        "skip_reasons": replay.skip_reasons, "ticket": replay._ticket[0],
        "ladder_registry": dict(rm._multi_tp._TP_LADDER_REGISTRY),
        "state": state,
    }, f)
out = {
    "runtime_sec": dt,
    "trades": replay.trades,
    "skip_reasons": {f"{a}|{b}": n for (a, b), n in replay.skip_reasons.items()},
    "mgmt_errors": len(rm.mgmt_errors),
    "mgmt_errors_sample": rm.mgmt_errors[:5],
}
with open(RESULT, "w") as f:
    json.dump(out, f)
print(f"CHUNK {chunk_idx} [{VARIANT}] done in {dt:.0f}s | trades so far: {len(replay.trades)} | bars {i0}-{i1} | mgmt_errors {len(rm.mgmt_errors)}")
