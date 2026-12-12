"""Close bot-managed XAUUSD exposure before the weekly broker close."""

from __future__ import annotations

import time
from datetime import datetime, timezone

from core.loss_pause_guard import (
    is_weekly_close_liquidation_window,
    is_weekly_market_close_blocked,
)
from core.mt5_compat import MT5_AVAILABLE, mt5
from core.mt5_time import classify_market_status
from core.trade_identity import MAGIC_TO_STRATEGY


_REPORTED_UNRESOLVED_WEEKS: set[tuple[int, int]] = set()
_last_tick_signature: tuple | None = None
_last_tick_change_monotonic: float | None = None


def _is_bot_order(item) -> bool:
    try:
        magic = int(getattr(item, "magic", 0) or 0)
    except (TypeError, ValueError, OverflowError):
        magic = 0
    comment = str(getattr(item, "comment", "") or "")
    known_bot_magics = set(MAGIC_TO_STRATEGY)
    known_bot_magics.update((2001, 4001, 8001, 9001, 10002))
    return magic in known_bot_magics or comment.startswith("F3-")


def _error_text(result) -> str:
    return (
        f"retcode={getattr(result, 'retcode', None)} "
        f"comment={getattr(result, 'comment', '')}"
    )


def _cancel_bot_pending_orders(mt5_module, symbol: str) -> tuple[int, list[str]]:
    orders = mt5_module.orders_get(symbol=symbol)
    if orders is None:
        return 0, ["PENDING_ORDER_STATE_UNAVAILABLE"]

    cancelled = 0
    errors = []
    for order in orders:
        if not _is_bot_order(order):
            continue
        try:
            result = mt5_module.order_send({
                "action": mt5_module.TRADE_ACTION_REMOVE,
                "order": int(order.ticket),
                "symbol": symbol,
            })
        except Exception as error:
            errors.append(
                f"CANCEL_ORDER_EXCEPTION:{getattr(order, 'ticket', 0)}:"
                f"{type(error).__name__}:{error}"
            )
            continue
        if result is not None and getattr(result, "retcode", None) == (
            mt5_module.TRADE_RETCODE_DONE
        ):
            cancelled += 1
        else:
            errors.append(
                f"CANCEL_ORDER_FAILED:{getattr(order, 'ticket', 0)}:"
                f"{_error_text(result)}"
            )
    return cancelled, errors


def _close_bot_positions(mt5_module, symbol: str) -> tuple[int, list[str]]:
    positions = mt5_module.positions_get(symbol=symbol)
    if positions is None:
        return 0, ["POSITION_STATE_UNAVAILABLE"]
    positions = [position for position in positions if _is_bot_order(position)]
    if not positions:
        return 0, []

    tick = mt5_module.symbol_info_tick(symbol)
    info = mt5_module.symbol_info(symbol)
    if tick is None or info is None:
        return 0, ["MARKET_DATA_UNAVAILABLE"]

    position_buy = getattr(mt5_module, "POSITION_TYPE_BUY", 0)
    position_sell = getattr(mt5_module, "POSITION_TYPE_SELL", 1)
    order_buy = getattr(mt5_module, "ORDER_TYPE_BUY", 0)
    order_sell = getattr(mt5_module, "ORDER_TYPE_SELL", 1)
    invalid_fill = getattr(mt5_module, "TRADE_RETCODE_INVALID_FILL", 10030)
    closed = 0
    errors = []

    for position in positions:
        position_type = getattr(position, "type", None)
        if position_type == position_buy:
            order_type = order_sell
            price = float(getattr(tick, "bid", 0.0) or 0.0)
        elif position_type == position_sell:
            order_type = order_buy
            price = float(getattr(tick, "ask", 0.0) or 0.0)
        else:
            errors.append(f"UNKNOWN_POSITION_TYPE:{getattr(position, 'ticket', 0)}")
            continue
        if price <= 0:
            errors.append(f"INVALID_CLOSE_PRICE:{getattr(position, 'ticket', 0)}")
            continue

        request = {
            "action": mt5_module.TRADE_ACTION_DEAL,
            "symbol": symbol,
            "position": int(position.ticket),
            "volume": float(position.volume),
            "type": order_type,
            "price": price,
            "deviation": 20,
            "magic": int(getattr(position, "magic", 0) or 0),
            "comment": f"F3-WC-{int(position.ticket)}"[:31],
        }
        filling_modes = []
        for mode in (
            getattr(mt5_module, "ORDER_FILLING_IOC", None),
            getattr(mt5_module, "ORDER_FILLING_FOK", None),
            getattr(mt5_module, "ORDER_FILLING_RETURN", None),
        ):
            if mode is not None and mode not in filling_modes:
                filling_modes.append(mode)

        last_result = None
        for mode in filling_modes:
            request["type_filling"] = mode
            try:
                last_result = mt5_module.order_send(request)
            except Exception as error:
                errors.append(
                    f"CLOSE_POSITION_EXCEPTION:{getattr(position, 'ticket', 0)}:"
                    f"{type(error).__name__}:{error}"
                )
                last_result = None
                break
            if last_result is not None and getattr(last_result, "retcode", None) == (
                mt5_module.TRADE_RETCODE_DONE
            ):
                closed += 1
                break
            if getattr(last_result, "retcode", None) != invalid_fill:
                break

        if last_result is None or getattr(last_result, "retcode", None) != (
            mt5_module.TRADE_RETCODE_DONE
        ):
            errors.append(
                f"CLOSE_POSITION_FAILED:{getattr(position, 'ticket', 0)}:"
                f"{_error_text(last_result)}"
            )

    return closed, errors


def _market_is_dealing(mt5_module, symbol: str) -> bool:
    """السوق بيتحرك؟ بنحكم من إن التيك بيتغيّر — تيك واقف = سوق مقفول، مفيش محاولة."""
    global _last_tick_signature, _last_tick_change_monotonic

    tick = mt5_module.symbol_info_tick(symbol)
    if tick is None:
        return False
    signature = tuple(
        getattr(tick, field, None) for field in ("time_msc", "time", "bid", "ask")
    )
    if _last_tick_signature is None:
        _last_tick_signature = signature
        return False
    if signature != _last_tick_signature:
        _last_tick_signature = signature
        _last_tick_change_monotonic = time.monotonic()
    if _last_tick_change_monotonic is None:
        return False
    quote = {
        "bid": str(getattr(tick, "bid", "")),
        "ask": str(getattr(tick, "ask", "")),
        "tick_age_seconds": str(
            max(0, int(time.monotonic() - _last_tick_change_monotonic))
        ),
    }
    return classify_market_status(quote) == "QUOTES_UPDATING"


def close_bot_positions_for_weekly_close(
    *,
    symbol: str,
    now: datetime | None = None,
    mt5_module=None,
    mt5_available: bool | None = None,
) -> dict:
    """Cancel bot pending orders and close bot positions during the configured hour.

    جوه نافذة الجمعة 22:00-23:00 بنحاول زي الأول.
    بعد ما النافذة تعدّي، لو لسه فيه صفقة بوت مفتوحة، بنعيد المحاولة كل دورة
    بس لما السوق يبقى بيتحرك فعلاً (التيك بيتغيّر)، عشان مبنبعتش أوامر
    إغلاق مرفوضة على سوق مقفول. صفقات الإيد مش بنلمسها خالص.
    """
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        raise ValueError("now must be timezone-aware")

    module = mt5 if mt5_module is None else mt5_module
    available = MT5_AVAILABLE if mt5_available is None else mt5_available
    in_close_window = is_weekly_close_liquidation_window(current_time)
    result = {
        "ok": True,
        "attempted": False,
        "cancelled_orders": 0,
        "closed_positions": 0,
        "remaining_positions": [],
        "errors": [],
        "report_unresolved": False,
    }

    if not is_weekly_market_close_blocked(current_time):
        result.update(ok=False, errors=["OUTSIDE_WEEKLY_CLOSE_BLOCK"])
        return result
    if not available or module is None:
        result.update(ok=False, errors=["MT5_UNAVAILABLE"])
        return result
    if getattr(module, "is_stub", False):
        result.update(ok=False, errors=["MT5_STUB_ACTIVE"])
        return result

    from core.settings import SHADOW_ONLY_RUNTIME

    if SHADOW_ONLY_RUNTIME:
        result.update(ok=False, errors=["SHADOW_ONLY_RUNTIME"])
        return result

    positions = module.positions_get(symbol=symbol)
    if positions is None:
        result.update(ok=False, errors=["POSITION_STATE_UNAVAILABLE"])
        return result
    bot_positions = [position for position in positions if _is_bot_order(position)]

    # جوه نافذة الجمعة بنحاول دايمًا (حتى لو مفيش صفقات، عشان نلغي الأوامر المعلّقة).
    # بعد ما النافذة تعدّي: بنعيد المحاولة بس لو لسه فيه صفقة بوت والسوق بيتحرك.
    if in_close_window:
        attempt = True
    else:
        attempt = bool(bot_positions) and _market_is_dealing(module, symbol)

    if attempt:
        result["attempted"] = True
        if in_close_window:
            cancelled, cancel_errors = _cancel_bot_pending_orders(module, symbol)
            result["cancelled_orders"] = cancelled
            result["errors"].extend(cancel_errors)
        closed, close_errors = _close_bot_positions(module, symbol)
        result["closed_positions"] = closed
        result["errors"].extend(close_errors)
        positions = module.positions_get(symbol=symbol)
        if positions is None:
            result["ok"] = False
            result["errors"].append("POSITION_STATE_UNAVAILABLE_AFTER_CLOSE")
            positions = []

    result["remaining_positions"] = [
        int(position.ticket)
        for position in positions
        if _is_bot_order(position)
    ]
    if result["remaining_positions"] and in_close_window:
        result["errors"].append(
            "BOT_POSITIONS_REMAINING_DURING_CLOSE_WINDOW:"
            + ",".join(map(str, result["remaining_positions"]))
        )

    if result["remaining_positions"] and not in_close_window:
        week_key = (current_time.isocalendar().year, current_time.isocalendar().week)
        if week_key not in _REPORTED_UNRESOLVED_WEEKS:
            _REPORTED_UNRESOLVED_WEEKS.add(week_key)
            result["report_unresolved"] = True
            result["ok"] = False

    if result["errors"]:
        result["ok"] = False
    return result
