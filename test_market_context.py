import asyncio
import unittest

from market_context import CoinMarketCapContext, base_asset, market_cap_bucket


class FakeRedis:
    def __init__(self):
        self.values = {}
        self.expirations = {}

    async def get(self, key):
        return self.values.get(key)

    async def set(self, key, value, ex=None):
        self.values[key] = value
        self.expirations[key] = ex


class TestMarketContext(unittest.TestCase):
    def test_base_asset_normalizes_quote_suffix(self):
        self.assertEqual(base_asset("BTCUSDT"), "BTC")
        self.assertEqual(base_asset("ETHBTC"), "ETH")

    def test_market_cap_bucket(self):
        self.assertEqual(market_cap_bucket(2_000_000_000), "1-10b")
        self.assertEqual(market_cap_bucket(0), "unknown")

    def test_cache_context_uses_ttl(self):
        async def run():
            redis = FakeRedis()
            context = CoinMarketCapContext(redis, api_key=None, ttl_seconds=300)
            await context.cache_context("BTCUSDT", {"market_cap": 1})
            cached = await context.get_cached_context("BTCUSDT")
            self.assertEqual(cached["market_cap"], 1)
            self.assertEqual(redis.expirations["cmc:context:BTCUSDT"], 300)

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
