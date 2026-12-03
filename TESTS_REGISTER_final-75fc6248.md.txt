# TESTS_REGISTER.md  (applied on owner's order Dec 2 2026, side branch only)

One line per test. Rules:
- Every line has: date, idea, bot version tested on, final number, verdict.
- Verdict: WORKED / FAILED / STALE (tested on an older version than the current one, re-run only if needed).
- Raw data (M1 file, signal pickles, trade lists) stay OUTSIDE the repo. The repo keeps only this register and short summaries.
- A new test is added only if it answers a clear question. Add the line the same day.
- R = profit in units of the trade's stop distance. Cost model unless noted: 0.24 USD round trip (Exness Standard estimate). Data: XAUUSD M1 2019-01-01 to 2026-11-13.
- A = 2019-22, B = 2023-26. "Control" = random entries with the same stop and target.

Bot version column: v100-main = main as of Nov 28 code + 6 fixes (be3bbfc). Plus2 = branch feature/fer3on-plus2.
Numbers below are the assistant's replay results as reported in chat (Nov 29 - Dec 2 2026). Rows marked (reconfirmed Dec 2) were re-run today on the rebuilt harness and matched exactly.

| # | Date | Idea | Version | Result (n trades, R) | Verdict |
|---|------|------|---------|----------------------|---------|
| 1 | Nov 29 | Replay of live DAILY+IMPULSE+SMC code, 2019-26, 0.01 lot | v100-main | combined PF about 1.0, no edge | FAILED |
| 2 | Nov 29-30 | Exit management (early break-even + tight trailing) | v100-main | cost money in replay | FAILED |
| 3 | Nov 29-30 | SMC (scoring, rewrites, concepts alone: OB, FVG, sweep, BOS/CHoCH, premium/discount) | v100-main / consolidated-local | no edge in any standalone concept | FAILED |
| 4 | Nov 29-30 | IMPULSE_RETEST original and 13 variants | v100-main | no edge alone (about +0.03R/trade) | FAILED (rule: untouched) |
| 5 | Nov 30 | DAILY: M30 vs M15, H4 gate | v100-main | M30 better over 8y (PF 1.35 vs 1.22), M15 better last 5.5m | STALE |
| 6 | Nov 30 | Donchian H1 breakout | donchian-* branches | small edge, mostly gold uptrend, no path to target | FAILED |
| 7 | Nov 30 | Currencies EURUSD/GBPUSD/USDJPY and silver | harness | no edge | FAILED |
| 8 | Nov 30 | Candle patterns at swing levels vs random | harness | not better than random | FAILED |
| 9 | Nov 30 | Higher open-trade limits | harness | more drawdown, not more profit | FAILED |
| 10 | Dec 1 | PLUS4 current (IMPULSE+TSM+BOS vote), no SMC | v100-main | about 1,020 trades, +46R, PF 1.19, mostly 2025-26 | WORKED weakly (kept as is) |
| 11 | Dec 1 | TSM alone / BOS alone | harness | TSM -111R, BOS -21R | FAILED |
| 12 | Dec 1 | PLUS4 rebuilt with inside bar + weekly-open retest | harness | fewer trades, negative R | FAILED |
| 13 | Dec 1 | Daily inside-bar window filter on IMPULSE (Plus 2) | Plus2 | 439 trades, +108.0R, A +49.4 / B +58.6, maxDD 21.6R (reconfirmed Dec 2) | WORKED (modest, concentrated in 2022) |
| 14 | Dec 1 | Inside-bar filter on all strategies | harness | strong 2019-22 only, hurt PLUS4 2023-26 | FAILED |
| 15 | Dec 1 | Documented D1 inside-bar breakout | harness | 220 trades, +44.0R, A +17.9 / B +26.1 (reconfirmed) | WORKED (both eras) |
| 16 | Dec 1 | Daily ATR break (B2) | harness | 82 trades, +37.0R, A +14.2 / B +22.8 (reconfirmed) | WORKED (small sample) |
| 17 | Dec 1 | Selective A+ filters on Plus 2 | Plus2 | none beat Plus 2 | FAILED |
| 18 | Dec 1 | 9 strategies from the zip (TSM, Donchian, FVG, BOS, OB, IMPULSE, mid-impulse reversal, P2 pullback) on the zip's own code | zip code | zip IMPULSE: 2,432 trades, -63.5R (reconfirmed) | FAILED |
| 19 | Dec 2 | Stop/target on H1 swings instead of M15 (Plus 2) | Plus2 | H1 stop + 2R: +49.5R vs +108.0R base; ATR x1/1.5/2/3: +64.8/+64.9/+39.4/+40.9R | FAILED (keep M15 stop) |
| 20 | Dec 2 | Same stop idea on inside-bar D1 and B2 | harness | IB +47.4R vs +44.0R; B2 +40.9R vs +37.0R, differences within chance | NO DIFFERENCE |
| 21 | Dec 2 | User's chart levels, out-of-sample from assumed drawing date about Sep 2 2026 (date NOT confirmed) | harness | 92 rejection trades, -18.0R, 27.2% win, no better than the same lines shifted 20-60 USD | NOT PROVEN (small sample) |
| 22 | Dec 2 | No-hindsight S/R + M5 rejection, 8 years | harness | -512R | FAILED |
| 23 | Dec 2 | Intraday hour-of-day, 48 cells (24 hours x long/short), 1.5 ATR stop, 1h hold | harness M15 | 0 cells positive in both eras after cost | FAILED |
| 24 | Dec 2 | Intraday families: N-bar momentum/reversal, session-open first 30 min, Asian range break/fade, prev-day high/low sweep/break, squeeze, Donchian 16/48/96; 3 stop/target settings = 114 configs | harness M15 | 0 of 114 positive in both eras; best overall +0.004R/trade | FAILED |
| 25 | Dec 2 | Same 114 configs only inside the Plus 2 inside-bar window | harness M15 | mean -0.082R vs -0.078R unfiltered; 3 of 114 positive in both eras (chance level) | FAILED (filter does not transfer) |
| 26 | Dec 2 | Hedge at -0.5R/-0.7R (opposite lot 1x or 2x, stopped at entry) | Plus2, IB, B2, zip IMPULSE | Plus 2: +108.0R -> +70.4R (1x), +32.8R (2x); worst trade -1.96R -> -4.0R / -6.1R; zip IMPULSE -63.5R -> -192R | FAILED |
| 27 | Dec 2 | Add same-direction lot at -0.5R (averaging down) | same | Plus 2 +155.6R (1x) but maxDD 21.6R -> 32.9R and worst trade -5.0R; zip IMPULSE -63.5R -> -135R | Leverage on an existing edge, not a new edge. Loses faster where no edge exists |
| 28 | Dec 1 | Exness cost lookup | web | about 0.24 USD/oz Standard, 0.15 Raw | INFO |

Checks done before numbers were reported (Dec 2): baselines reproduced exactly (439/+108.0, 220/+44.0, 82/+37.0, 2432/-63.5); 168 trades hand-checked on raw M1; 48 H1 stops/targets re-derived in separate code; new intraday engine checked on sample trades vs a separate bar-by-bar loop (exact match); hedge engine checked on 4 triggered trades vs a separate loop (exact match). Same-bar ties: stop wins. No look-ahead: entry at the open after the signal bar closes.

## Video queue 3-22 (drafted lines, not applied by order; 2026-12-02)
#33 V3 Liquidity sweep + FVG + CISD (8s clip): tested as sweep+FVG retest (see #50). NOT PROVEN, rejected.
#34 V4 Supply/demand 4H>1H>15m>5m (zones, FVG reaction, M5 break-retest-close): zones are by eye; components tested (#50, #51). NOT PROVEN.
#35 V5 Fib 1.618 text clip, no spoken rule: UNTESTABLE.
#36 V6 Daily levels 4580/4475/4430 and range break: discretionary levels. UNTESTABLE.
#37 V7 Break and retest, continuation vs reversal at HH/HL: tested (#51). Rejected on M15/M5, zero on H1.
#38 V8 Paid indicators (volume based) + EMA trend table: volume absent; EMA50 cross tested, -143 to -599R. Rejected.
#39 V9 Buy/sell dots + filter, indicator unnamed: UNTESTABLE.
#40 V10 Quarter theory, 9:45-10:07 NY window: range claim true (1.9x) but it is the NY open, not a special window. Time filter idea only.
#41 V11 Anti-SMC talk, no strategy: NOT A STRATEGY.
#42 V12 No rule stated: UNTESTABLE.
#43 V13 Silent screen with levels: UNTESTABLE.
#44 V14 Trendline 3rd touch, small lot: 3rd touch zero on H1 (-4R), negative M15. Rejected.
#45 V15 Market cycles (no reversal from consolidation): compression breakout and fade tested. No edge.
#46 V16 Trade recap 370 dollars: UNTESTABLE.
#47 V17 Liquidity and stop explanation: concept only. UNTESTABLE.
#48 V18 Sweep + FVG retest long: tested, all variants negative. Rejected.
#49 V19 Bearish OB + MSS + FVG + 50% retest red close: tested, all negative. Rejected.
#50 V20 H1 break, M15 retest zone, new structure: covered by break-retest tests. Rejected.
#51 V21 Six S/R signs (TF, bounce strength, touches, round number, confluence, zone): touches and round numbers tested. Round numbers no edge. Touch#2 H1 +0.13R but placebo levels give the same, so it is not the levels. NOT PROVEN.
#52 V22 Momentum (strong candles, pullback, 10-bar momentum cross): negative on M5/M15. Rejected.
(Numbering inside the lines is by video; refs #50/#51 above point to the V18/V20 and V20/V21 lines, to be re-cut when the user orders the register applied.)

## Follow-ups (2026-12-02, drafted, not applied)
#53 OLD-LEVEL 2ND TOUCH (video 21/14) AND "GENERIC BOUNCE": the earlier positive result (+110 to +810R) was a BUG in my signal list order (unsorted signals fed to the serial trade gate, outcome-dependent selection). With signals sorted by time: H1 touch#2 -222R (0.24) / -163R (0.15), M15 -1653R / -1182R, touch#3 negative too. Level-free bounce also negative. DEAD. Earlier cost table for this effect VOID.
#54 HARNESS AUDIT: best-case scenario (tie to target, cost 0.05): rejected ideas about zero, none significantly positive. Cost reruns 0.16/0.15/0.11 for the video-22 pullback M15: +31R/+32R/+40R on 509 trades (t about 1, era B about 0). Small near-miss only. Signal lists sorted and de-duplicated in the runner from now on; sweep/FVG, break/retest, order block rerun to confirm (pending).
#55 V22 pullback continuation M15 deep scan (2 strong + 1-2 small pullback candles, mirrored, sorted runner): at cost 0.15 509 trades +31.7R, mean +0.062R, bootstrap 95% -0.039 to +0.169R (includes zero). Long +35.6R, short -3.9R (buy-side only). 18-setting neighbourhood: 7 of 18 positive at 0.15/0.16, 11 of 18 at 0.11, only the wick-ratio 0.65 column positive. About $10 a year on 0.01 lot. NOT PROVEN, closed.
