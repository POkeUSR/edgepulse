import asyncio
import time
import unittest
from unittest.mock import AsyncMock

from super_alerts import cooldown_allows, detect_price_move


class TestSuperAlerts(unittest.TestCase):
    def make_context(self, prices, current_price, last_update=None, volumes=None):
        now_ms = time.time() * 1000
        timestamps = [
            now_ms - (len(prices) - index - 1) * 60 * 1000
            for index in range(len(prices))
        ]
        return {
            "realtime": {
                "last_price": current_price,
                "last_update": last_update or now_ms,
            },
            "prices": prices,
            "volumes": volumes or [],
            "timestamps": timestamps,
        }

    def test_detects_up_move_from_window_low(self):
        context = self.make_context(
            prices=[100, 101, 102, 103, 104],
            current_price=105.1,
        )

        alert = detect_price_move("TESTUSDT", context, 5, 5)

        self.assertIsNotNone(alert)
        self.assertEqual(alert["type"], "super_alert")
        self.assertEqual(alert["direction"], "up")
        self.assertEqual(alert["symbol"], "TESTUSDT")
        self.assertAlmostEqual(alert["change_pct"], 5.1)
        self.assertEqual(alert["window_minutes"], 5)

    def test_detects_down_move_from_window_high(self):
        context = self.make_context(
            prices=[100, 103, 106, 105, 104],
            current_price=100,
        )

        alert = detect_price_move("TESTUSDT", context, 5, 5)

        self.assertIsNotNone(alert)
        self.assertEqual(alert["direction"], "down")
        self.assertAlmostEqual(alert["change_pct"], 5.66)

    def test_ignores_small_move(self):
        context = self.make_context(
            prices=[100, 101, 102, 103, 104],
            current_price=104.9,
        )

        alert = detect_price_move("TESTUSDT", context, 5, 5)

        self.assertIsNone(alert)

    def test_requires_full_window(self):
        context = self.make_context(prices=[100, 101], current_price=106)

        alert = detect_price_move("TESTUSDT", context, 5, 5)

        self.assertIsNone(alert)

    def test_volume_filter_blocks_low_volume_move(self):
        prices = [100 for _ in range(60)] + [100, 101, 102, 103, 104]
        volumes = [10 for _ in range(60)] + [5, 5, 5, 5, 5]
        context = self.make_context(prices=prices, current_price=105.1, volumes=volumes)

        alert = detect_price_move("TESTUSDT", context, 5, 5, min_volume_ratio=1.5)

        self.assertIsNone(alert)

    def test_cooldown_uses_symbol_direction_key(self):
        redis_client = AsyncMock()
        redis_client.set.return_value = True
        alert = {
            "symbol": "TESTUSDT",
            "direction": "up",
            "timestamp": 1_778_000_000_000,
        }

        allowed = asyncio.run(cooldown_allows(redis_client, alert, 30))

        self.assertTrue(allowed)
        redis_client.set.assert_awaited_once_with(
            "super_alert:last:TESTUSDT:up",
            "1778000000000",
            ex=1800,
            nx=True,
        )

    def test_cooldown_blocks_existing_key(self):
        redis_client = AsyncMock()
        redis_client.set.return_value = None
        alert = {
            "symbol": "TESTUSDT",
            "direction": "down",
            "timestamp": 1_778_000_000_000,
        }

        allowed = asyncio.run(cooldown_allows(redis_client, alert, 30))

        self.assertFalse(allowed)


if __name__ == "__main__":
    unittest.main()
