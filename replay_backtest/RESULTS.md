# Replay campaign results - 2026-11-29

23 months of real XAUUSD M1 data (2025-01-01 to 2026-11-13, 665,285 bars,
histdata/Dukascopy lineage). Real v100 entry pipeline, fixed 0.01 lot,
$1000 start, $0.30/oz round-trip spread; commission variant adds $7/lot RT
(-$0.07 per trade). Neutral news/session/brain stubs (see README). Running
equity is chronological; trough = lowest equity point, final = end equity.

## All strategies combined (spread-only)

| Run | trades | WR | PF | net | avgW | avgL | trough | final |
|---|---|---|---|---|---|---|---|---|
| UNMANAGED (entries + SL/TP only) | 1654 | 29.6% | 1.05 | +$922.57 | $36.62 | -$14.62 | $834.71 | $1922.57 |
| FULL live management | 1724 | 47.6% | 0.95 | -$625.53 | $15.07 | -$14.36 | $269.82 | $374.47 |
| V1 no ladder (BE + trailing) | 1724 | 47.6% | 0.99 | -$91.97 | $15.72 | -$14.36 | $774.69 | $908.03 |
| V2 no ladder, no BE (trailing only) | 1660 | 29.6% | 1.05 | +$915.52 | $36.63 | -$14.60 | $836.44 | $1915.52 |
| V3 ladder + BE, no trailing | 1682 | 37.2% | 1.01 | +$151.21 | $25.79 | -$15.10 | $779.13 | $1151.21 |
| V4 ladder as designed (fractional) | 1724 | 47.6% | 0.97 | -$395.68 | $15.35 | -$14.36 | $485.00 | $604.32 |
| V5 = FULL + min-lot TP fix (proposed, NOT in repo) | 1724 | 47.6% | 0.99 | -$91.97 | $15.72 | -$14.36 | $774.69 | $908.03 |

With commission: UNMANAGED +$806.79 | FULL -$746.21 | V1 -$212.65 |
V2 +$799.32 | V3 +$33.47 | V4 -$516.36 | V5 -$212.65.

## Per strategy (spread-only net / PF)

| Run | SMC | DAILY | IMPULSE_RETEST |
|---|---|---|---|
| UNMANAGED | +$128.79 / 1.04 | +$320.14 / 1.14 | +$473.64 / 1.04 |
| FULL | -$222.10 / 0.92 | -$71.39 / 0.96 | -$332.04 / 0.96 |
| V1 | +$143.44 / 1.05 | +$96.63 / 1.05 | -$332.04 / 0.96 |
| V2 | +$109.41 / 1.03 | +$321.80 / 1.14 | +$484.31 / 1.04 |
| V3 | -$353.37 / 0.88 | -$7.93 / 1.00 | +$512.51 / 1.05 |
| V4 | -$65.82 / 0.98 | +$2.18 / 1.00 | -$332.04 / 0.96 |

## Per-mechanism attribution (23 months, 0.01 lot, spread-only)

- Break-even @+1R + ATR trailing together: **-$1,014.54** (UNMANAGED -> V1).
  The largest single destroyer. Trailing's marginal cost with ladder+BE on:
  -$776.74 (V3 -> FULL).
- Degenerate TP ladder at 0.01 lot: **-$533.56** (V1 -> FULL).
- Ladder even executed exactly as designed (fractional 50/30/20 partials):
  still **-$303.71** vs no ladder (V1 vs V4). The ladder is negative EV on
  these signals at any lot size; the rounding degeneracy adds -$229.85 more
  (FULL vs V4).
- Proposed min-lot fix (V5, skip a partial that step-rounding would inflate
  into a full close at a non-final target): recovers the entire degeneracy
  cost, FULL -$625.53 -> -$91.97. At 0.01 lot every partial is degenerate,
  so the ladder becomes a no-op and V5 == V1 exactly.

## Structural findings

1. **TP1 closes the whole position at minimum lot.**
   `execution/tp_monitor._round_volume` floors the 50% TP1 partial
   (0.005 lot) up to the 0.01 volume step, so the DEAL request closes 100%
   of the position at 1.2R. Measured: SMC 195 TP1 exits vs 3 full-TP exits;
   DAILY 158 vs 5. The 2026-08-19 RR settings patch assumed only half the
   position closes at TP1; at 0.01 lot it is all of it.
2. **Break-even gates the trailing.** In `core/position_trailing.py`, Stage 2
   (ATR trailing) requires SL >= entry, which only the Stage 1 break-even
   sets. With BE disabled (V2), trailing never fires and results equal the
   unmanaged baseline (delta -$7). BE is what arms the trailing.
3. Trailing distances: SMC 1.5xATR/$4 floor, DAILY 2.0xATR/$5 floor + D1
   swing floor, IMPULSE_RETEST fallback 1.0xATR/$5 floor, $15 cap
   (settings). IMPULSE's entire managed loss comes from this trailing
   (avg win $50.94 -> $21.36); it has no ladder profile, so V1=FULL=V4 for
   it. BE without trailing (V3) leaves IMPULSE at +$512.51, above unmanaged.
4. SMC is the exception: BE+trailing alone helps it (+$143.44 vs +$128.79);
   the degenerate ladder then costs it $365.54. With ladder+BE on, its
   trailing is protective (V3 is SMC's worst variant).

## Live vs replay (Jul-Nov 2026)

Live record: 300 trades, PF 0.94, net -$210 (SMC 179t PF 0.74; DAILY 14t
PF 1.85; IMPULSE_RETEST 9t PF 3.22). Managed replay same window: 359t,
PF 0.72, net -$800.72 (unmanaged: 353t, PF 0.83, -$653.80). Same losing
regime; SMC matches (live 0.74 vs replay 0.75/0.85). The live edge on
IMPULSE/DAILY comes from trade SELECTION (news filter, session scoring,
brain/master score - all neutral stubs here): live took 9 IMPULSE trades
where replay takes ~160. Exit management is not the difference.

## Notes and caveats

- Data ends 2026-11-13; the Nov 15-27 futures tail was excluded; Nov-Dec
  2024 missing. Fixed 0.01 lot. Management at M1-close granularity.
- Trade counts rise slightly with management because earlier exits free
  position slots and cooldowns sooner; entry logic is identical.
- Historical correction: an earlier same-day report quoted a -86% equity
  trough for the baseline; that was a per-quarter artifact (stats reset
  equity per quarter). The true baseline running trough is $834.71 (-16.5%
  from start; max peak-to-trough $1,261.55 from a $2,096 peak). All
  per-period net figures were unaffected.
- Best configuration tested: no exit management at all. Every managed
  variant is worse; the full live stack costs $1,548.10 over 23 months at
  minimum lot. Nothing in the trading code was changed by this campaign.

## 2026-11-29 - BE / trailing variants and per-strategy mix

Same data, costs, 0.01 lot, min-lot-fixed tp_monitor (c232903, ladder is a no-op at 0.01 lot). Spread-only net, start $1,000. Zero management errors in all runs.

| Config | Trades | WR | PF | Net | Net +$7/lot comm | Trough |
|---|---|---|---|---|---|---|
| Unmanaged | 1654 | 29.6% | 1.05 | +$922.57 | +$806.79 | $834.71 |
| Managed on main (BE@1R, trail as-is) | 1724 | - | 0.99 | -$91.97 | -$212.65 | $774.69 |
| v6 BE@2R, trail as-is | 1678 | - | 1.04 | +$672.61 | +$555.15 | $924.82 |
| v7 BE@1R, trail ATR x2 | 1723 | - | 1.01 | +$109.72 | -$10.89 | $896.23 |
| v8 BE@2R + trail x2 | 1678 | 33.8% | 1.04 | +$727.95 | +$610.49 | $965.36 |
| v9 mix: SMC BE@1R+trail x2, DAILY BE@2R+trail x2, IMPULSE BE@1R no trail | 1706 | 44.5% | 0.98 | -$266.92 | -$386.34 | $478.00 |
| v10 mix: same as v9 but IMPULSE unmanaged | 1683 | 36.3% | 1.06 | +$908.29 | +$790.48 | $876.30 |

Per strategy (spread-only net):

| | Unmanaged | v8 | v9 | v10 |
|---|---|---|---|---|
| SMC | +$128.79 | +$148.32 | +$260.46 | +$134.86 |
| DAILY | +$320.14 | +$205.45 | +$223.94 | +$245.60 |
| IMPULSE_RETEST | +$473.64 | +$374.18 | -$751.32 | +$527.83 |

(v7 alone, run separately: SMC +$367.32, PF 1.13. v6 alone: IMPULSE +$401.18.)

Findings:
- BE trigger +1R -> +2R is worth about +$765 on its own. Early BE scratches runners.
- No managed config beats unmanaged. Best single global config is v8 (+$727.95, shallower trough).
- v10 ties unmanaged (-$14) with a slightly shallower trough ($876 vs $835). Management adds no money at 0.01 lot.
- Separate-run gains do not add up in one run: SMC's +$367 under v7 became +$135 in v10 because strategies share position slots.
- IMPULSE with BE@1R (+$0.50 buffer) and no trailing is the worst IMPULSE setting: TP exits fall from 229 to 150 (-$751).

Correction: an earlier "BE only, no trailing" figure (+$512 for IMPULSE) was wrong. The BE stage lives inside update_position_trailing, so the variant that skipped trailing also skipped BE; the +$512 was effectively unmanaged IMPULSE.

The v9/v10 mixes are not expressible in current settings (BREAK_EVEN_R1 and trailing are global). Harness-only hypotheticals (MIX_CFG in replay_mgmt.py).
