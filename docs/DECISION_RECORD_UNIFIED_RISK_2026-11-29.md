# Decision record: blocked-signal log and structure timeframe (2026-11-29) - LOCAL, NOT PUSHED

Orders: owner via WhatsApp 2026-11-29 10:56 PM ("تمام" to plans A and B) and 11:10 PM (rework: no new obstacles, risk stays high, balance always $1000, one setting for the structure timeframe, every strategy independent).

## What
1. core/unified_risk.py: no rule here blocks or limits any trade. Any signal still blocked by a filter (now the Donchian D1 ADX-rising gate) is logged to data/analytics/unified_risk/blocks.jsonl with entry/SL/TP; an hourly resolver adds the hypothetical result (first touch of SL/TP on M1 bars, SL wins ties) to blocks_resolved.jsonl.
2. settings.STRUCTURE_STOP_TIMEFRAME (default M15, env override, values M1 M5 M15 M30 H1 H4): the swing-structure timeframe for the DAILY stop and target (main._structure_stop_timeframe). IMPULSE_RETEST, TSM and PLUS4 are defined on M15 and are not affected.
Removed from the first version: one trade per bar per direction, open-risk cap, daily risk budget, 3% single-trade ceiling, risk 0.5%. Donchian risk stays 5.0% (trial settings unchanged: halt loss $300, max lot 0.20).
Not touched: IMPULSE_RETEST, PLUS4, DAILY logic, existing per-strategy cap and hedge policy (open question for the owner).

## Why
Owner wants more trades, high risk kept, no new obstacles, and a testable structure timeframe. Replay evidence for the ADX gate is in DECISION_RECORD_DONCHIAN_ADX_GATE_2026-11-29.md.

## Caveats
Donchian still uses SL 2 ATR / TP 3R (what the replay tested), not M15 swings. Changing it to swings needs a new replay first.

## Update 11:28 PM (owner: "تمام موافق نفذ")
1. Limits loosened: MAX_OPEN_TRADES 4 -> 10; max open per strategy 1 -> 3 for DAILY, TSM, PLUS4 (IMPULSE_RETEST stays 1); per-symbol-direction cap 2 -> 10; same-strategy opposite positions allowed for DAILY, TSM, PLUS4 (IMPULSE_RETEST keeps the old block).
2. Structure timeframe is per strategy: settings.STRUCTURE_STOP_TIMEFRAMES (default M15, env STRUCTURE_STOP_TIMEFRAME_DAILY). Wired for DAILY. TSM/PLUS4 stop and signal share the same M15 candles, IMPULSE untouched, so they are not wired.
3. Minimum-distance swing rule in core/adaptive_sl_tp_engine.py (param min_swing_distance_atr, default 0 = unchanged for everyone): if the chosen confirmed swing is closer than N x ATR to entry, use the nearest earlier confirmed swing that is far enough; buffer beyond it stays 0.10 ATR (so the stop never touches the swing). DAILY uses settings.STRUCTURE_STOP_MIN_ATR = 1.5. The 1.5 is a CHOICE from replay, not a live constant.
Replay (2019-2026, entries of DAILY n=1308 and Donchian H1-20 n=1310, M1 first-touch exits, $0.30 spread, 0.01 lot, confirmed 2/2 swings, TP = 2R): see the report. Result in short: M1/M5 stops lose to spread; M15 is the first profitable timeframe; M30/H1 score higher but with wider stops; the minimum-distance rule helps DAILY at M15 (PF 1.08 -> 1.28) and does nothing for Donchian. Swing-touch target did not beat 2R.
Not changed: Donchian SL/TP (2 ATR / 3R); swing stops for Donchian did not clearly beat it (train PF below 1).

## Update 11:35 PM (owner: "خليه m 30 وارفع")
DAILY structure timeframe default is now M30 (STRUCTURE_STOP_TIMEFRAMES["DAILY"]="M30"), min distance stays 1.5 ATR. Other strategies keep the M15 fallback. Back to M15 = env STRUCTURE_STOP_TIMEFRAME_DAILY=M15.
Replay with DAILY live-path TP (nearest same-timeframe swing between 1.5R and 3.2R, else fallback RR 2.8 = median live DAILY RR, a CHOICE), 2019-2026, 0.01 lot, $0.30 spread, PF$ (train 2019-22 / test 2023-26):
M15 min1.5 1.26 (0.97/1.38), median stop $8.5; M30 min1.5 1.34 (1.11/1.43), median stop $13.4; H1 min1.5 1.36 (1.04/1.49), $17.5. H1 gets 83% of its profit from 2025-26 and SELL loses (0.86); M30 is the most even across years (SELL 1.08).
Caveats: clean 2/2 pivot replay, not the live swing list; unmanaged exits; variants tried.

## Update 12:16 AM 2026-11-30 (owner: "رجعه")
DAILY structure timeframe default reverted to M15 (min distance stays 1.5 ATR). M30 and H1 remain available with STRUCTURE_STOP_TIMEFRAME_DAILY. Reason: in the live-logic 5.5-month portfolio replay M15 did better than M30 for DAILY (the live code picks the protected swing, so stops are wider than in the clean-pivot replay). Long-history M15 vs M30 replay still running; results go in the report.

## Update 1:31 AM 2026-11-30 (owner: "نفذ 30 وارفعه")
DAILY structure timeframe default set back to M30 (min distance 1.5 ATR). M15 and H1 remain available with STRUCTURE_STOP_TIMEFRAME_DAILY. Reason: DAILY-only replay 2019-2026 with live logic: M30 n=1157 net +$4112 PF 1.35 (train 1.15, test 1.43) vs M15 n=1259 +$2431 PF 1.22 (train 1.02, test 1.29); M30 better in 7 of 8 years. The 5.5-month all-strategy replay favoured M15 (+$218 vs -$27) but has only about 70 DAILY trades. Caveats: SL/TP + D1 trail only, gold uptrend 2024-26 supplies most profit.
