# Structural Stop and Target Update

## Stop

- SMC and IMPULSE_RETEST anchor the stop on the latest confirmed H1 pivot for the entry direction; the entry itself stays on the M5/M15 retest.
- DAILY keeps the M15 pivot for its stop, with structure and ATR from closed H4 candles.
- BUY: latest eligible low below entry.
- SELL: latest eligible high above entry.
- Adds 0.10 ATR buffer in the default structural-stop helper (IMPULSE_RETEST passes the H1 ATR).
- Preserves the selected structural distance in the finalizer.

## Target

- SMC reads the target from the same H1 swing structure as its stop.
- IMPULSE_RETEST keeps the builder's reward-risk and applies it to the final H1 stop distance.
- DAILY uses the nearest viable structural swing in the entry direction.
- BUY: swing high, equal high, or liquidity zone above entry.
- SELL: swing low, equal low, or liquidity zone below entry.
- Structural targets are not shortened by the secondary ATR target ceiling.

## Finalization

- Broker minimum stop floor is enforced.
- Structural stop distance is retained.
- TP is rescaled against the final enforced stop to preserve RR.
- TP tiers are recalculated from the final stop and their fixed RR.
- This update does not change strategy entry candidates or activate live authority.
