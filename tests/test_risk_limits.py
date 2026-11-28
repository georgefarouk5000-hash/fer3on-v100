from datetime import datetime, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from core.daily_loss_guard import get_daily_loss_status
from core.risk_limits import (
    daily_loss_limit_usd,
    max_lot_for_trade_risk,
    trade_risk_limit_usd,
    total_open_risk_limit_usd,
)


class RiskLimitTests(unittest.TestCase):
    def test_structural_stop_marker_is_strategy_agnostic(self):
        from core.sl_tp_finalizer import is_structural_stop

        self.assertTrue(is_structural_stop({"selected_stop_source": "structure"}))
        self.assertFalse(is_structural_stop({"selected_stop_source": "atr"}))
        self.assertFalse(is_structural_stop(None))

    def test_structural_stop_finalizer_does_not_apply_fixed_distance_cap(self):
        from core.sl_tp_finalizer import finalize_sl_tp

        result = finalize_sl_tp(
            symbol="XAUUSD",
            sl_dist_raw=30,
            tp_dist_raw=60,
            point=0.01,
            strategy="TSM",
            atr=1,
            structural_stop=True,
        )

        self.assertTrue(result["valid"], result["stop_reason"])
        self.assertEqual(result["sl_dist"], 30)
        self.assertIsNone(result["sl_cap"])
        self.assertFalse(result["sl_cap_applied"])

    def test_structural_target_preserves_level_beyond_atr_ceiling(self):
        from core.sl_tp_finalizer import finalize_sl_tp, is_structural_target

        self.assertTrue(
            is_structural_target({"selected_target_source": "M15_SWING"})
        )
        self.assertFalse(is_structural_target({"selected_target_source": "RR"}))

        with patch("core.sl_tp_finalizer.get_tp_cap_multiplier", return_value=2):
            with patch("core.sl_tp_finalizer.get_tp_sl_multiplier", return_value=2):
                structural = finalize_sl_tp(
                    symbol="XAUUSD",
                    sl_dist_raw=20,
                    tp_dist_raw=80,
                    point=0.01,
                    strategy="TSM",
                    atr=10,
                    structural_stop=True,
                    structural_target=True,
                )
                ordinary = finalize_sl_tp(
                    symbol="XAUUSD",
                    sl_dist_raw=20,
                    tp_dist_raw=80,
                    point=0.01,
                    strategy="TSM",
                    atr=10,
                    structural_stop=True,
                )

        self.assertTrue(structural["valid"], structural["stop_reason"])
        self.assertEqual(structural["tp_dist"], 80)
        self.assertFalse(structural["tp_was_atr_capped"])
        self.assertEqual(ordinary["tp_dist"], 40)
        self.assertTrue(ordinary["tp_was_atr_capped"])

    def test_account_relative_limits(self):
        self.assertEqual(daily_loss_limit_usd(200), 50)
        self.assertEqual(daily_loss_limit_usd(1000), 250)
        self.assertEqual(trade_risk_limit_usd(200), 20)
        self.assertEqual(trade_risk_limit_usd(1000), 100)
        self.assertEqual(total_open_risk_limit_usd(1000), 250)

    def test_wide_structural_stop_keeps_minimum_lot_under_ten_percent(self):
        lot = max_lot_for_trade_risk(
            balance=936,
            stop_distance=70,
            tick_value=1,
            tick_size=0.01,
            volume_step=0.01,
        )
        self.assertEqual(lot, 0.01)
        self.assertLessEqual(lot * 70 / 0.01, trade_risk_limit_usd(936))

    def test_minimum_lot_is_not_allowed_over_ten_percent(self):
        lot = max_lot_for_trade_risk(
            balance=600,
            stop_distance=70,
            tick_value=1,
            tick_size=0.01,
            volume_step=0.01,
        )
        self.assertEqual(lot, 0)

    def test_authority_uses_25_percent_open_exposure_cap(self):
        from core import portfolio_risk_authority as authority

        authority.__test_reset__()
        authority._STATE.open_trades.append(
            {
                "ticket": 1,
                "strategy": "SMC",
                "direction": "SELL",
                "symbol": "XAUUSD",
                "lot": 0.01,
                "risk_percent": 10.0,
            }
        )
        status = {
            "daily_loss": 0,
            "daily_pnl": 0,
            "day_start_balance": 1000,
            "daily_loss_limit_usd": 250,
        }
        with patch.object(authority, "get_daily_loss_status", return_value=status):
            decision = authority.evaluate_risk(
                strategy="TSM",
                direction="BUY",
                requested_risk_percent=0.75,
                ml_advice_enabled=False,
                candidate_meta={"symbol": "XAUUSD"},
            )

        self.assertTrue(decision.approved, decision.rejection_reason)
        self.assertNotEqual(decision.rejection_reason, "EXPOSURE_LIMIT_HIT")
        authority.__test_reset__()

    def test_daily_loss_uses_all_account_trades_and_day_start_balance(self):
        deals = [
            SimpleNamespace(
                symbol="XAUUSD", time_msc=1, time=1, ticket=1,
                profit=-100, commission=-2, swap=0, fee=0,
            ),
            SimpleNamespace(
                symbol="US30", time_msc=2, time=2, ticket=2,
                profit=50, commission=0, swap=0, fee=0,
            ),
        ]

        class FakeMT5:
            def history_deals_get(self, *_args):
                return deals

            def positions_get(self):
                return [SimpleNamespace(profit=-60, swap=0)]

            def account_info(self):
                return SimpleNamespace(balance=948)

        status = get_daily_loss_status(
            now=datetime(2026, 1, 1, 12, tzinfo=timezone.utc),
            mt5_client=FakeMT5(),
        )

        self.assertEqual(status["realized_pnl"], -52)
        self.assertEqual(status["floating_pnl"], -60)
        self.assertEqual(status["daily_loss"], 112)
        self.assertEqual(status["day_start_balance"], 1000)
        self.assertEqual(status["daily_loss_limit_usd"], 250)

    def test_execution_volume_cap_uses_live_balance_and_stop(self):
        from core import trade_executor

        class FakeMT5:
            def symbol_info(self, _symbol):
                return SimpleNamespace(
                    trade_tick_value=1,
                    trade_tick_size=0.01,
                    point=0.01,
                    volume_step=0.01,
                    volume_min=0.01,
                )

            def account_info(self):
                return SimpleNamespace(balance=936)

            def positions_get(self):
                return ()

            def orders_get(self):
                return ()

        request = {"price": 4000, "sl": 3930, "volume": 0.02}
        with (
            patch.object(trade_executor, "mt5", FakeMT5()),
            patch(
                "core.daily_loss_guard.get_daily_loss_status",
                return_value={
                    "daily_loss_limit_usd": 250,
                    "daily_loss": 0,
                    "day_start_balance": 1000,
                },
            ),
        ):
            allowed, reason = trade_executor._cap_request_volume_to_trade_risk(
                request, "XAUUSD"
            )

        self.assertTrue(allowed, reason)
        self.assertEqual(request["volume"], 0.01)

    def test_execution_volume_obeys_remaining_daily_open_risk_budget(self):
        from core import trade_executor

        class FakeMT5:
            POSITION_TYPE_BUY = 0

            def symbol_info(self, _symbol):
                return SimpleNamespace(
                    trade_tick_value=1,
                    trade_tick_size=0.01,
                    point=0.01,
                    volume_step=0.01,
                    volume_min=0.01,
                )

            def account_info(self):
                return SimpleNamespace(balance=936)

            def positions_get(self):
                return [
                    SimpleNamespace(
                        symbol="XAUUSD",
                        sl=3990,
                        price_current=4000,
                        volume=0.01,
                        type=0,
                    )
                ]

            def orders_get(self):
                return ()

        request = {"price": 4000, "sl": 3930, "volume": 0.02}
        with (
            patch.object(trade_executor, "mt5", FakeMT5()),
            patch(
                "core.daily_loss_guard.get_daily_loss_status",
                return_value={
                    "daily_loss_limit_usd": 250,
                    "daily_loss": 230,
                    "day_start_balance": 1000,
                },
            ),
        ):
            allowed, reason = trade_executor._cap_request_volume_to_trade_risk(
                request, "XAUUSD"
            )

        self.assertFalse(allowed)
        self.assertEqual(reason, "TRADE_RISK_LIMIT_BELOW_MIN_LOT")

    def test_smart_sizing_allows_wide_stop_at_minimum_lot_under_limit(self):
        from core import risk_manager

        class FakeMT5:
            def symbol_info(self, _symbol):
                return SimpleNamespace(
                    trade_tick_value=1,
                    trade_tick_size=0.01,
                    point=0.01,
                    volume_step=0.01,
                )

        status = {
            "daily_loss": 0,
            "daily_loss_limit_usd": 250,
        }
        with (
            patch.object(risk_manager, "TESTING_MODE", False),
            patch.object(risk_manager, "mt5", FakeMT5()),
            patch.object(risk_manager, "_get_daily_loss_status", return_value=status),
            patch.object(risk_manager, "cooldown_active", return_value=False),
        ):
            lot, _raw_lot, reasons = risk_manager.calculate_smart_lot(
                balance=936,
                risk_percent=1,
                sl_dist=70,
                session="LONDON",
                market_regime="TRENDING",
                structural_stop=True,
            )

        self.assertEqual(lot, 0.01)
        self.assertFalse(any("RISK_LIMIT_BELOW_MIN_LOT" in reason for reason in reasons))
        self.assertLessEqual(lot * 70 / 0.01, trade_risk_limit_usd(936))


if __name__ == "__main__":
    unittest.main()
