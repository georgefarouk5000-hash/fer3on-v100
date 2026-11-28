# Structural Stop and Target Update

## Stop

- Uses the latest confirmed M15 pivot for the entry direction.
- BUY: latest eligible low below entry.
- SELL: latest eligible high above entry.
- Adds 0.10 M15 ATR buffer in the default structural-stop helper.
- Preserves the selected structural distance in the finalizer.

## Target

- Uses the nearest viable structural swing in the entry direction.
- BUY: swing high, equal high, or liquidity zone above entry.
- SELL: swing low, equal low, or liquidity zone below entry.
- Structural targets are not shortened by the secondary ATR target ceiling.

## Finalization

- Broker minimum stop floor is enforced.
- Structural stop distance is retained.
- TP is rescaled against the final enforced stop to preserve RR.
- TP tiers are recalculated from the final stop and their fixed RR.
- This update does not change strategy entry candidates or activate live authority.
