import asyncio
import json
import unittest
from unittest.mock import ANY, AsyncMock, MagicMock

from storage import RedisStorage


class TestRedisStorage(unittest.TestCase):
    def setUp(self):
        self.storage = RedisStorage()
        self.storage.redis = MagicMock()

    def make_pipeline(self):
        pipe = MagicMock()
        pipe.execute = AsyncMock()
        manager = MagicMock()
        manager.__aenter__ = AsyncMock(return_value=pipe)
        manager.__aexit__ = AsyncMock(return_value=None)
        self.storage.redis.pipeline.return_value = manager
        return pipe

    async def async_test_update_ticker(self):
        pipe = self.make_pipeline()
        await self.storage.update_ticker("BTCUSDT", 50000.0)
        pipe.hset.assert_any_call("realtime:BTCUSDT", "last_price", 50000.0)
        pipe.hset.assert_any_call("realtime:BTCUSDT", "last_update", ANY)
        pipe.execute.assert_awaited_once()

    async def async_test_get_context(self):
        pipe = self.make_pipeline()
        pipe.execute.return_value = [
            {"last_price": "50000"},
            ["50000"],
            ["1000"],
            ["50000"],
            ["50100"],
            ["49900"],
            ["50000000"],
            ["0"],
            ["1609459200000"],
        ]
        context = await self.storage.get_context("BTCUSDT")
        self.assertIn("realtime", context)
        self.assertIn("prices", context)
        self.assertEqual(context["prices"], [50000.0])
        self.assertEqual(context["highs"], [50100.0])
        self.assertEqual(context["timestamps"], [1609459200000.0])
        self.assertIn("quality", context)
        self.assertEqual(context["quality"]["symbol"], "BTCUSDT")
        self.assertIn("insufficient_history", context["quality"]["skip_reasons"])

    async def async_test_get_liquidation_context(self):
        self.storage.redis.zrangebyscore = AsyncMock(
            return_value=[
                json.dumps(
                    {
                        "position_side": "Buy",
                        "notional_usd": 1000,
                        "timestamp_ms": 100,
                    }
                ),
                json.dumps(
                    {
                        "position_side": "Sell",
                        "notional_usd": 4000,
                        "timestamp_ms": 200,
                    }
                ),
            ]
        )

        context = await self.storage.get_liquidation_context("BTCUSDT", 5)

        self.assertEqual(context["long_liq_usd"], 1000)
        self.assertEqual(context["short_liq_usd"], 4000)
        self.assertEqual(context["total_liq_usd"], 5000)
        self.assertEqual(context["event_count"], 2)

    def test_update_ticker(self):
        asyncio.run(self.async_test_update_ticker())

    def test_get_context(self):
        asyncio.run(self.async_test_get_context())

    def test_get_liquidation_context(self):
        asyncio.run(self.async_test_get_liquidation_context())


if __name__ == "__main__":
    unittest.main()
