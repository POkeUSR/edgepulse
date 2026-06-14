import asyncio
import time
import unittest
from unittest.mock import AsyncMock

from liquidation_alerts import cooldown_allows, detect_liquidation_alert


def make_market_context(prices, current_price=None):
    now_ms = time.time() * 1000
    timestamps = [
        now_ms - (len(prices) - index - 1) * 60_000
        for index in range(len(prices))
    ]
    return {
        "realtime": {
            "last_price": current_price if current_price is not None else prices[-1],
            "last_update": now_ms,
        },
        "prices": prices,
        "timestamps": timestamps,
        "quality": {"is_usable": True},
    }


class TestLiquidationAlerts(unittest.TestCase):
    def test_detects_bullish_short_liquidation_pressure(self):
        alert = detect_liquidation_alert(
            "SOLUSDT",
            make_market_context([100, 101, 102, 103, 104, 105]),
            {"long_liq_usd": 1_000_000, "short_liq_usd": 4_000_000},
            min_total_usd=500_000,
            min_imbalance_ratio=3,
            min_price_change_pct=1,
            window_minutes=5,
        )

        self.assertIsNotNone(alert)
        self.assertEqual(alert["type"], "liquidation_alert")
        self.assertEqual(alert["status"], "BULLISH")
        self.assertEqual(alert["direction"], "up")
        self.assertIn("шорты", alert["reasoning"][0])

    def test_detects_bearish_long_liquidation_pressure(self):
        alert = detect_liquidation_alert(
            "BTCUSDT",
            make_market_context([105, 104, 103, 102, 101, 100]),
            {"long_liq_usd": 5_000_000, "short_liq_usd": 1_000_000},
            min_total_usd=500_000,
            min_imbalance_ratio=3,
            min_price_change_pct=1,
            window_minutes=5,
        )

        self.assertIsNotNone(alert)
        self.assertEqual(alert["status"], "BEARISH")
        self.assertEqual(alert["direction"], "down")
        self.assertIn("лонги", alert["reasoning"][0])

    def test_blocks_low_total_liquidations(self):
        alert = detect_liquidation_alert(
            "SOLUSDT",
            make_market_context([100, 101, 102, 103, 104, 105]),
            {"long_liq_usd": 10_000, "short_liq_usd": 100_000},
            min_total_usd=500_000,
            min_imbalance_ratio=3,
            min_price_change_pct=1,
            window_minutes=5,
        )

        self.assertIsNone(alert)

    def test_blocks_when_price_does_not_confirm(self):
        alert = detect_liquidation_alert(
            "SOLUSDT",
            make_market_context([105, 104, 103, 102, 101, 100]),
            {"long_liq_usd": 1_000_000, "short_liq_usd": 4_000_000},
            min_total_usd=500_000,
            min_imbalance_ratio=3,
            min_price_change_pct=1,
            window_minutes=5,
        )

        self.assertIsNone(alert)

    def test_cooldown_uses_symbol_status_key(self):
        redis_client = AsyncMock()
        redis_client.set.return_value = True
        alert = {
            "symbol": "SOLUSDT",
            "status": "BULLISH",
            "timestamp": 1_778_000_000_000,
        }

        allowed = asyncio.run(cooldown_allows(redis_client, alert, 15))

        self.assertTrue(allowed)
        redis_client.set.assert_awaited_once_with(
            "liquidation_alert:last:SOLUSDT:BULLISH",
            "1778000000000",
            ex=900,
            nx=True,
        )


if __name__ == "__main__":
    unittest.main()
