import time
import unittest

from relative_strength import build_relative_strength, percent_change, tradingview_url


def make_context(now_ms, start_price, end_price, points=16, volume=10.0):
    timestamps = [now_ms - (points - index - 1) * 60_000 for index in range(points)]
    prices = [
        start_price + (end_price - start_price) * index / (points - 1)
        for index in range(points)
    ]
    return {
        "realtime": {
            "last_price": prices[-1],
            "last_update": now_ms,
            "bid_depth": 1000.0,
            "ask_depth": 1200.0,
        },
        "timestamps": timestamps,
        "prices": prices,
        "volumes": [volume for _ in prices],
    }


class TestRelativeStrength(unittest.TestCase):
    def test_percent_change_uses_selected_window(self):
        now_ms = time.time() * 1000
        context = make_context(now_ms, 100.0, 110.0, points=16)

        change, error = percent_change(context["timestamps"], context["prices"], 15)

        self.assertIsNone(error)
        self.assertAlmostEqual(change, 10.0)

    def test_builds_ranked_alt_leaders_vs_btc(self):
        now_ms = time.time() * 1000
        contexts = {
            "BTCUSDT": make_context(now_ms, 100.0, 101.0),
            "SOLUSDT": make_context(now_ms, 100.0, 106.0),
            "ETHUSDT": make_context(now_ms, 100.0, 105.0),
            "ETHBTC": make_context(now_ms, 100.0, 120.0),
        }

        result = build_relative_strength(
            contexts,
            symbols=["BTCUSDT", "SOLUSDT", "ETHUSDT", "ETHBTC"],
            window="15m",
            min_alt_change=5.0,
            min_excess=3.0,
            now_ms=now_ms,
        )

        self.assertEqual(result["summary"]["btc_change_pct"], 1.0)
        self.assertEqual(result["summary"]["matched_count"], 2)
        self.assertEqual([row["symbol"] for row in result["leaders"]], ["SOLUSDT", "ETHUSDT"])
        self.assertEqual(result["leaders"][0]["rank"], 1)
        self.assertEqual(result["leaders"][0]["tradingview_url"], tradingview_url("SOLUSDT"))

    def test_returns_empty_when_btc_history_is_insufficient(self):
        now_ms = time.time() * 1000
        contexts = {
            "BTCUSDT": make_context(now_ms, 100.0, 101.0, points=10),
            "SOLUSDT": make_context(now_ms, 100.0, 106.0, points=16),
        }

        result = build_relative_strength(
            contexts,
            symbols=["BTCUSDT", "SOLUSDT"],
            window="15m",
            now_ms=now_ms,
        )

        self.assertEqual(result["leaders"], [])
        self.assertIsNone(result["summary"]["btc_change_pct"])
        self.assertEqual(result["summary"]["matched_count"], 0)


if __name__ == "__main__":
    unittest.main()
