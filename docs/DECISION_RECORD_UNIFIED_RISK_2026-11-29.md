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
