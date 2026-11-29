# Decision record: Donchian D1 "ADX rising" gate (2026-11-29)

Order: owner, WhatsApp 2026-11-29 10:37 PM: push and enable item 2 for demo testing.

## What
The live Donchian demo module (core/donchian/runtime.py) now opens a trade only when ADX(14, Wilder) of the last closed D1 bar is above ADX of the bar before it. Same rule for BUY and SELL. If D1 history is missing it blocks (fail closed). Enabled by default, no flag, no shadow code.
Not touched: DAILY, IMPULSE_RETEST, PLUS4, main.

## Why (replay evidence, 2019 to Nov 2026, 0.01 lot, $0.30 spread)
- All 8 Donchian streams: base R-PF 1.10 (train 1.06, test 1.14) -> gated 1.26 (train 1.28, test 1.24); removed trades 0.96.
- H1-20 stream (the one running live): base 1.09 -> 1.21 (train 1.29, test 1.15); removed 0.99.
- Not applied to DAILY: it made DAILY worse (1.21 -> 1.09).

## Caveats
About 32 gate variants were tried (multiple-comparison risk). The 8 streams overlap. The gain is modest. Needs a forward demo test; no promise of profit. Open positions keep their broker SL/TP, unchanged.

## Tests
tests/test_donchian_adx_gate.py: ADX maths equals an independent reference; on real XAUUSD D1 bars (2004 bars) it matches the replay frame exactly (max diff 0.0); gate is symmetric (mirrored prices give the same answer); both runtime branches and fail-closed are covered.
