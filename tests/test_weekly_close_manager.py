from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import core.settings
from core.loss_pause_guard import (
    is_weekly_close_liquidation_window,
    is_weekly_market_close_blocked,
)
from core.weekly_close_manager import close_bot_positions_for_weekly_close


CAIRO = ZoneInfo("Africa/Cairo")


class FakeMT5:
    is_stub = False
    POSITION_TYPE_BUY = 0
    POSITION_TYPE_SELL = 1
    ORDER_TYPE_BUY = 0
    ORDER_TYPE_SELL = 1
    ORDER_FILLING_IOC = 1
    ORDER_FILLING_FOK = 0
    ORDER_FILLING_RETURN = 2
    TRADE_ACTION_DEAL = 1
    TRADE_ACTION_REMOVE = 8
    TRADE_RETCODE_DONE = 10009
    TRADE_RETCODE_INVALID_FILL = 10030

    def __init__(self, positions=(), orders=(), *, fail_closes=False):
        self.positions = list(positions)
        self.orders = list(orders)
        self.fail_closes = fail_closes
        self.requests = []

    def positions_get(self, *, symbol):
        return tuple(self.positions)

    def orders_get(self, *, symbol):
        return tuple(self.orders)

    def symbol_info_tick(self, symbol):
        return SimpleNamespace(bid=100.0, ask=100.2)

    def symbol_info(self, symbol):
        return SimpleNamespace()

    def order_send(self, request):
        self.requests.append(dict(request))
        if request["action"] == self.TRADE_ACTION_REMOVE:
            self.orders = [
                order for order in self.orders
                if order.ticket != request["order"]
            ]
        elif not self.fail_closes:
            self.positions = [
                position for position in self.positions
                if position.ticket != request["position"]
            ]
        return SimpleNamespace(
            retcode=10030 if self.fail_closes else self.TRADE_RETCODE_DONE,
            comment="rejected" if self.fail_closes else "done",
        )


def _position(ticket, *, magic, side):
    return SimpleNamespace(
        ticket=ticket,
        symbol="XAUUSD",
        magic=magic,
        comment="",
        type=side,
        volume=0.01,
    )


def test_weekly_close_window_is_one_hour_before_friday_close():
    before = datetime(2026, 11, 20, 21, 59, tzinfo=CAIRO)
    start = datetime(2026, 11, 20, 22, 0, tzinfo=CAIRO)
    close = datetime(2026, 11, 20, 23, 0, tzinfo=CAIRO)

    assert not is_weekly_market_close_blocked(before)
    assert is_weekly_market_close_blocked(start)
    assert is_weekly_close_liquidation_window(start)
    assert is_weekly_close_liquidation_window(
        datetime(2026, 11, 20, 22, 59, 59, tzinfo=CAIRO)
    )
    assert not is_weekly_close_liquidation_window(close)


def test_closes_bot_positions_and_cancels_bot_orders_only(monkeypatch):
    monkeypatch.setattr(core.settings, "SHADOW_ONLY_RUNTIME", False)
    mt5_module = FakeMT5(
        positions=[
            _position(1, magic=2001, side=FakeMT5.POSITION_TYPE_BUY),
            _position(2, magic=8001, side=FakeMT5.POSITION_TYPE_SELL),
            _position(3, magic=0, side=FakeMT5.POSITION_TYPE_BUY),
        ],
        orders=[
            SimpleNamespace(ticket=10, magic=2001, comment=""),
            SimpleNamespace(ticket=11, magic=0, comment="manual"),
        ],
    )

    result = close_bot_positions_for_weekly_close(
        symbol="XAUUSD",
        now=datetime(2026, 11, 20, 22, 0, tzinfo=CAIRO),
        mt5_module=mt5_module,
        mt5_available=True,
    )

    assert result["ok"]
    assert result["closed_positions"] == 2
    assert result["cancelled_orders"] == 1
    assert result["remaining_positions"] == []
    assert [request.get("position") for request in mt5_module.requests
            if request["action"] == FakeMT5.TRADE_ACTION_DEAL] == [1, 2]
    assert mt5_module.positions[0].ticket == 3
    assert mt5_module.orders[0].ticket == 11


def test_reports_failed_close_and_keeps_remaining_ticket_visible(monkeypatch):
    monkeypatch.setattr(core.settings, "SHADOW_ONLY_RUNTIME", False)
    mt5_module = FakeMT5(
        positions=[_position(1, magic=2001, side=FakeMT5.POSITION_TYPE_BUY)],
        fail_closes=True,
    )

    result = close_bot_positions_for_weekly_close(
        symbol="XAUUSD",
        now=datetime(2026, 11, 20, 22, 10, tzinfo=CAIRO),
        mt5_module=mt5_module,
        mt5_available=True,
    )

    assert not result["ok"]
    assert result["remaining_positions"] == [1]
    assert any("CLOSE_POSITION_FAILED:1" in error for error in result["errors"])


def test_after_market_close_does_not_send_orders_and_reports_unresolved_once():
    mt5_module = FakeMT5(
        positions=[_position(991, magic=8001, side=FakeMT5.POSITION_TYPE_SELL)]
    )
    after_close = datetime(2026, 11, 20, 23, 1, tzinfo=CAIRO)

    first = close_bot_positions_for_weekly_close(
        symbol="XAUUSD",
        now=after_close,
        mt5_module=mt5_module,
        mt5_available=True,
    )
    second = close_bot_positions_for_weekly_close(
        symbol="XAUUSD",
        now=after_close,
        mt5_module=mt5_module,
        mt5_available=True,
    )

    assert first["remaining_positions"] == [991]
    assert first["report_unresolved"]
    assert not second["report_unresolved"]
    assert mt5_module.requests == []


def test_shadow_runtime_never_sends_weekly_close_orders(monkeypatch):
    monkeypatch.setattr(core.settings, "SHADOW_ONLY_RUNTIME", True)
    mt5_module = FakeMT5(
        positions=[_position(1, magic=2001, side=FakeMT5.POSITION_TYPE_BUY)]
    )

    result = close_bot_positions_for_weekly_close(
        symbol="XAUUSD",
        now=datetime(2026, 11, 20, 22, 0, tzinfo=CAIRO),
        mt5_module=mt5_module,
        mt5_available=True,
    )

    assert not result["ok"]
    assert result["errors"] == ["SHADOW_ONLY_RUNTIME"]
    assert mt5_module.requests == []
