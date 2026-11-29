"""Isolated live runner for the symmetric (BUY and SELL) Donchian H1-20 trend trial (DEMO).

Self-contained on purpose: it does not use the shared risk engine, lot engine,
trailing, break-even or TP ladder, so the 5% risk and the fixed SL/TP are exactly
what the replay tested. It only touches positions carrying DONCHIAN_MAGIC.

Rules (match replay): on each new closed H1 bar, BUY if close > highest high of the
previous 20 bars, SELL if close < lowest low of the previous 20 bars.
SL = 2*ATR(14), TP = 3R, market order, one open position at a time. Symmetric: no
direction is blocked.

Switches, all must allow trading:
  settings.DONCHIAN_RUNTIME_ENABLED  (True by default)
  D1 ADX(14) must be rising (last closed D1 bar vs the one before), BUY and SELL alike
  file  data/DONCHIAN_STOP           (create it to stop new entries at once)
  automatic halt when realized P&L of this magic since trial start <= -DONCHIAN_HALT_LOSS_USD
Open positions are never closed by this module; they keep their broker SL/TP.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from core import unified_risk
from core.donchian.signal import atr, d1_adx_rising, donchian_signal, lot_size

LOG_PATH = "data/analytics/donchian/events.jsonl"
STATE_PATH = "data/analytics/donchian/state.json"
STOP_FILE = "data/DONCHIAN_STOP"

_last_bar_time: Optional[int] = None


def _log(event: str, **fields) -> None:
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        rec = {"ts": datetime.now(timezone.utc).isoformat(), "event": event, **fields}
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, default=str) + "\n")
    except Exception:
        pass
    print(f"DONCHIAN {event} " + " ".join(f"{k}={v}" for k, v in fields.items()))


def _trial_start() -> datetime:
    try:
        with open(STATE_PATH, encoding="utf-8") as fh:
            return datetime.fromisoformat(json.load(fh)["trial_start_utc"])
    except Exception:
        start = datetime.now(timezone.utc)
        os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
        with open(STATE_PATH, "w", encoding="utf-8") as fh:
            json.dump({"trial_start_utc": start.isoformat()}, fh)
        return start


def realized_pnl_since_start(mt5, magic: int) -> Optional[float]:
    """Sum of closed-deal profit+swap+commission for this magic since trial start. None = unknown."""
    try:
        start = _trial_start() - timedelta(hours=3)
        deals = mt5.history_deals_get(start, datetime.now(timezone.utc) + timedelta(days=2))
        if deals is None:
            return None
        total = 0.0
        for d in deals:
            if int(getattr(d, "magic", 0) or 0) != magic:
                continue
            if getattr(d, "entry", None) == getattr(mt5, "DEAL_ENTRY_IN", 0):
                continue
            total += float(getattr(d, "profit", 0) or 0) + float(getattr(d, "swap", 0) or 0) \
                + float(getattr(d, "commission", 0) or 0)
        return total
    except Exception:
        return None


_last_resolve: float = 0.0


def _maybe_resolve_blocks(symbol: str, mt5) -> None:
    """Hourly: add the hypothetical result (SL/TP first touch on M1) to logged blocks."""
    global _last_resolve
    now = datetime.now(timezone.utc).timestamp()
    if now - _last_resolve < 3600:
        return
    _last_resolve = now

    def get_m1(start: float):
        rows = mt5.copy_rates_range(symbol, mt5.TIMEFRAME_M1, datetime.fromtimestamp(start, timezone.utc),
                                    datetime.now(timezone.utc))
        return [] if rows is None else [{"time": float(r["time"]), "high": float(r["high"]),
                                         "low": float(r["low"])} for r in rows]
    try:
        unified_risk.resolve_blocks(get_m1)
    except Exception:
        pass


def run_donchian(symbol: str, mt5, cfg: dict, balance_fn: Callable[[], Optional[float]],
                 execution_allowed_fn: Optional[Callable[[], tuple]] = None) -> Optional[dict]:
    """One main-loop tick. Returns the order result dict when an order was sent, else None."""
    global _last_bar_time
    if not cfg.get("enabled", False):
        return None
    if mt5 is None:
        return None
    _maybe_resolve_blocks(symbol, mt5)
    magic = int(cfg["magic"])
    rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_H1, 1, 120)  # start_pos=1 -> closed bars only
    if rates is None or len(rates) < 60:
        return None
    bar_time = int(rates[-1]["time"])
    if bar_time == _last_bar_time:
        return None
    _last_bar_time = bar_time
    bars = [{"high": float(r["high"]), "low": float(r["low"]), "close": float(r["close"])} for r in rates]
    sig = donchian_signal(bars, int(cfg.get("channel", 20)), float(cfg.get("sl_atr", 2.0)), float(cfg.get("tp_r", 3.0)))
    if sig is None:
        return None
    direction = sig["direction"]  # "BUY" or "SELL", both traded
    base = {"bar_time": bar_time, "direction": direction, "channel_high": sig["channel_high"],
            "channel_low": sig["channel_low"], "sl_dist": round(sig["sl_dist"], 3)}

    # D1 ADX-rising gate (symmetric: applies to BUY and SELL alike). Fails closed.
    d1 = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_D1, 1, 300)  # closed D1 bars only
    d1_bars = None if d1 is None else [
        {"high": float(r["high"]), "low": float(r["low"]), "close": float(r["close"])} for r in d1]
    rising = d1_adx_rising(d1_bars)
    if rising is None:
        _log("BLOCKED", reason="D1_ADX_UNAVAILABLE_FAIL_CLOSED", **base)
        return None
    if not rising:
        _log("SKIP", reason="D1_ADX_NOT_RISING", **base)
        _c = float(bars[-1]["close"])
        _s = 1 if direction == "BUY" else -1
        unified_risk.log_filter_block(
            filter_name="D1_ADX_NOT_RISING", strategy="DONCHIAN", direction=direction, entry=_c,
            sl=_c - _s * sig["sl_dist"], tp=_c + _s * sig["tp_dist"], symbol=symbol)
        return None

    if os.path.exists(STOP_FILE):
        _log("BLOCKED", reason="STOP_FILE_PRESENT", **base)
        return None
    if execution_allowed_fn is not None:
        ok, why = execution_allowed_fn()
        if not ok:
            _log("BLOCKED", reason="TRADING_EXECUTION_DISABLED", detail=why, **base)
            return None
    pnl = realized_pnl_since_start(mt5, magic)
    if pnl is None:
        _log("BLOCKED", reason="HISTORY_UNAVAILABLE_FAIL_CLOSED", **base)
        return None
    if pnl <= -float(cfg.get("halt_loss_usd", 300.0)):
        _log("BLOCKED", reason="TRIAL_LOSS_HALT", realized_pnl=round(pnl, 2), **base)
        return None
    positions = mt5.positions_get(symbol=symbol)
    if positions is None:
        _log("BLOCKED", reason="POSITION_STATE_UNAVAILABLE", **base)
        return None
    if any(int(getattr(p, "magic", 0) or 0) == magic for p in positions):
        _log("SKIP", reason="DONCHIAN_POSITION_ALREADY_OPEN", **base)
        return None
    tick = mt5.symbol_info_tick(symbol)
    info = mt5.symbol_info(symbol)
    if tick is None or info is None:
        _log("BLOCKED", reason="TICK_OR_SYMBOL_UNAVAILABLE", **base)
        return None
    spread = float(tick.ask) - float(tick.bid)
    if spread < 0 or spread > float(cfg.get("max_spread", 0.60)):
        _log("BLOCKED", reason="SPREAD_LIMIT", spread=round(spread, 3), **base)
        return None
    balance = balance_fn()
    if balance is None or balance <= 0:
        _log("BLOCKED", reason="BALANCE_UNAVAILABLE", **base)
        return None
    sl_dist, tp_dist = sig["sl_dist"], sig["tp_dist"]
    min_stop = float(getattr(info, "trade_stops_level", 0) or 0) * float(getattr(info, "point", 0.01) or 0.01)
    if sl_dist < max(3.0, min_stop):  # replay dropped stops < $3
        _log("SKIP", reason="STOP_TOO_TIGHT", min_stop=max(3.0, min_stop), **base)
        return None
    lot = lot_size(balance, float(cfg["risk_pct"]), 1, sl_dist,
                   vol_min=float(getattr(info, "volume_min", 0.01) or 0.01),
                   vol_step=float(getattr(info, "volume_step", 0.01) or 0.01),
                   vol_max=float(cfg.get("max_lot", 0.20)))
    if lot <= 0:
        _log("BLOCKED", reason="LOT_ZERO", **base)
        return None
    risk_usd_plan = lot * 100.0 * sl_dist
    target_risk = balance * float(cfg["risk_pct"]) / 100.0
    if risk_usd_plan > float(cfg.get("max_risk_mult", 2.0)) * target_risk:
        _log("SKIP", reason="MIN_LOT_RISK_TOO_HIGH", lot=lot, risk_usd=round(risk_usd_plan, 2),
             target_risk=round(target_risk, 2), **base)
        return None
    digits = int(getattr(info, "digits", 2) or 2)
    if direction == "BUY":
        entry = float(tick.ask)
        sl = round(entry - sl_dist, digits)
        tp = round(entry + tp_dist, digits)
        order_type = mt5.ORDER_TYPE_BUY
    else:
        entry = float(tick.bid)
        sl = round(entry + sl_dist, digits)
        tp = round(entry - tp_dist, digits)
        order_type = mt5.ORDER_TYPE_SELL
    filling = getattr(info, "filling_mode", None)
    if filling not in (0, 1, 2):
        filling = mt5.ORDER_FILLING_IOC
    req = {
        "action": mt5.TRADE_ACTION_DEAL, "symbol": symbol, "volume": float(lot),
        "type": order_type, "price": entry, "sl": sl, "tp": tp, "deviation": 20,
        "magic": magic, "comment": "F3-DONCHIAN", "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": filling,
    }
    risk_usd = lot * 100.0 * sl_dist
    _log("ORDER_SEND", entry=entry, sl=sl, tp=tp, lot=lot, risk_usd=round(risk_usd, 2),
         risk_pct_actual=round(100 * risk_usd / balance, 2), balance=round(balance, 2), **base)
    res = mt5.order_send(req)
    code = getattr(res, "retcode", None)
    _log("ORDER_RESULT", retcode=code, order=getattr(res, "order", None),
         fill=getattr(res, "price", None), comment=getattr(res, "comment", None))
    return {"retcode": code, "request": req}
