# TSM CHOCH-Retest Strategy

For the durable decision history and performance-review procedure, see
[`TSM_TRACKING.md`](./TSM_TRACKING.md).

TSM is a standalone multi-timeframe strategy. Its entry pattern is formed from
closed M15 candles: 48-bar momentum, a confirmed CHOCH, a separate retest, and
a later closed-candle acceptance. The latest closed M5 candle must close beyond
the preceding three M5 bars' high (BUY) or low (SELL), in the signal direction.
A clear opposing H1 or D1 swing bias blocks the signal; neutral or unavailable
D1 structure does not block it.

The stop is selected from the latest confirmed, prominent M15 swing: a low for
BUY or a high for SELL. A swing must have at least 1.0 ATR prominence on both
sides, and the stop is placed 0.15 M15 ATR beyond its wick. TSM does not cap
this structural distance by a fixed ATR multiple. The target is selected from
the nearest viable opposing M15, H1, or D1 swing; the next farther structural
target is recorded as context. The shared finalizer preserves both structural
levels rather than applying its conventional stop-distance cap or target ATR
ceiling. Existing position sizing and portfolio-risk checks remain in force,
so a correct structural stop can still cause an order to be rejected by those
separate safety gates.

All timeframes are filtered to candles fully closed at the M15 decision time.
If closed M5 or H1 context is unavailable, TSM waits rather than evaluating an
incomplete setup. D1 context is optional.

The signal, structure, and structural-exit rules follow the FER3ON Next TSM
implementation. ATR uses the corrected rolling-window calculation: the saved
Next implementation currently references the wrong prior close for the first
bar in the ATR window, so its faulty ATR behavior is intentionally not copied.
The two projects maintain separate code paths; a historical parity spot-check
is evidence of similarity, not proof of exact equivalence on all inputs.
The project runner evaluates 512 closed M15 bars for the entry pattern.
Project-specific execution and portfolio guards remain separate and may
change which candidates are allowed to trade.

The final shared-core, corrected-ATR five-window filter comparison is
documented in
[`data/backtests/fer3on_next_vs_project_tsm_filters_final_2026-11-05.md`](../data/backtests/fer3on_next_vs_project_tsm_filters_final_2026-11-05.md).

The project configuration explicitly enables the TSM runner and global order
submission. The global gate applies to **all strategy paths**, not only TSM. Set
`FER3ON_TSM_ENABLED=False` to disable TSM, or
`FER3ON_TRADING_ENABLED=False` to disable order submission across the bot.
`FER3ON_SHADOW_ONLY=True` still blocks orders. The execution path retains the
existing portfolio and order-risk checks. TSM has its own strategy identity
and MT5 magic number (`9001`).
Without an explicit `FER3ON_TRADING_ENABLED=True`, order submission remains
disabled by default. These settings are read at process startup; restart the bot for code or
environment changes to take effect.

The earlier offline TSM replay is research evidence, not a live-performance
claim. It used sampled historical windows, OHLC data without broker costs, and
the FER3ON Next replay engine. See the final shared-core filter comparison for
the updated research result and its limitations.
