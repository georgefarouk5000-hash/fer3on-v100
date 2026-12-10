# fer3on v100 - Faithful Replay Backtest Harness

Offline replay of the bot's REAL decision code on historical XAUUSD data.
Nothing here touches live trading; it imports the repo's own modules and
drives them through a fake MT5 adapter. Added 2026-11-29. Results of the
first full campaign are in `RESULTS.md`.

## What it drives (project's own code, not reimplemented)

- `main._build_live_snapshot`, `main._select_strategy_snapshot`,
  `main._build_order_request`, and the phase2 unified authority
  (`core.phase2_unified_authority` + `core.fer3on_decision_authority`).
- Strategy modules: `core/smc_entry_engine.py`, `core/daily/signal.py`
  (`daily_setup_from_rates`), `core/impulse_retest_strategy.py`,
  `core/structural_stop.py`.
- In the management runner (`replay_mgmt.py`), the live exit-management
  stack also runs, through the real modules:
  `core.position_trailing.update_position_trailing` (break-even at +1R with
  $0.50 buffer, then ATR trailing) and `execution.tp_monitor.process_tp_ladders`
  (multi-TP ladder registered at open via `execution.multi_tp.compute_tp_prices`,
  exactly as `core/trade_executor.py` does it).
- The ML layer is inert, exactly as in the live deployment (the four model
  files are absent from the repo; scoring is advisory-only at defaults).

## Data

- Expected: a pandas pickle of M1 bars, columns `ts` (datetime64, ET wall
  time), `o`, `h`, `l`, `c`, `v`. Set `FER3ON_M1_PKL` or place the file at
  `replay_backtest/data/xauusd_m1.pkl` (the `data/` folder is gitignored on
  purpose; market data is not committed).
- The campaign dataset: 665,285 M1 bars, 2025-01-01 18:00 ET to
  2026-11-13 16:58 ET, histdata.com / Dukascopy lineage, cross-validated
  against a second source in November 2026. Caveats: coverage ends
  2026-11-13 (the Nov 15-27 tail available elsewhere is basis-adjusted GC=F
  futures and was excluded); Nov-Dec 2024 is missing.
- Timestamps are shifted ET +7h inside the harness to broker-server wall
  time (EET), matching the live server convention. M5/M15/H1/H4/D1 are
  derived from M1 by aggregation.
- Run `python3 validate_data.py path/to/m1.pkl` before trusting a new file.

## How to run

```bash
# from the repo root
export FER3ON_M1_PKL=/path/to/xauusd_m1.pkl

# baseline (entries + SL/TP exits only), 12 sequential chunks (~6 min total)
for n in $(seq 0 11); do python3 replay_backtest/run_chunk.py $n 12; done

# with the live trade-management stack (TP ladder + break-even + trailing)
for n in $(seq 0 11); do python3 replay_backtest/run_chunk_mgmt.py $n 12; done

# management variants (harness-only switches; repo code is never modified)
#   v1 = no TP ladder (BE + trailing)        v2 = no ladder, no BE
#   v3 = ladder + BE, no trailing            v4 = ladder with fractional
#        partials ("as designed", no 0.01-step degeneracy)
#   v6 = BE@2R     v7 = trail ATR x2     v8 = both
#   v9 = per-strategy mix (SMC BE@1R+trail x2, DAILY BE@2R+trail x2, IMPULSE BE@1R no trail)
#   v10 = same but IMPULSE unmanaged (see MIX_CFG in replay_mgmt.py)
#   note: BE lives inside update_position_trailing, so skipping trailing skips BE too
for n in $(seq 0 11); do FER3ON_VARIANT=v1 python3 replay_backtest/run_chunk_mgmt.py $n 12; done

python3 replay_backtest/analyze_results.py
```

Chunks resume from `out/replay_state*.pkl`; delete the state file for a
fresh run. Results land in `out/replay_result*.json`.

## Cost model, sizing, stubs (read before comparing numbers)

- Fixed 0.01 lot, $1000 starting balance (the live 0.01-lot floor behavior).
- Costs: $0.30/oz round-trip spread baked into net; the `+$7/lot` round-trip
  commission variant is computed by `analyze_results.py`.
- Neutral stubs (named, not faked): news filter always inactive, session
  confidence 50, brain/master score neutral, fixed ET+7h offset, cooldown
  and daily-loss limits enforced from `core/settings.py` against replay
  state. These stubs are why replay trade SELECTION differs from live
  (live took 9 IMPULSE_RETEST trades Jul-Nov 2026 where replay takes ~160).
- Offline management runs need `TRADING_ENABLED=True`: the harness sets it
  as an environment flag only (live runs with `FER3ON_TRADING_ENABLED=true`;
  the repo default False fail-closes every `order_send`, including SL/TP
  modifications and partial closes).

## No look-ahead: how it is enforced

- `FakeMT5.copy_rates_from_pos` serves only bars whose end time is <= the
  replay clock; the forming bar is stubbed to the current price with zero
  volume. An assertion fires if any served bar ends after the clock - it
  never fired across the full 665k-bar campaign.
- Decisions are made at M5 bar close (M15 for IMPULSE_RETEST) using closed
  bars only; exits are evaluated on subsequent M1 bars, stop-loss first on
  same-bar SL+TP ambiguity (pessimistic).
- Management runs at M1-bar-close granularity (live runs every few seconds);
  SL changes take effect from the next M1 bar (slightly conservative).

## Files

- `replay.py` - baseline runner: real entry pipeline, SL/TP exits, FakeMT5.
- `replay_mgmt.py` - same + the real exit-management stack and variants.
- `run_chunk.py`, `run_chunk_mgmt.py` - chunked drivers (state/result files).
- `validate_data.py` - sanity checks for a new M1 pickle.
- `analyze_results.py` - per-run / per-strategy stats from the JSON results.
- `RESULTS.md` - the 2026-11-29 campaign: every run, per-mechanism
  attribution, and the two structural findings (min-lot TP1 round-up,
  break-even gating the trailing).
