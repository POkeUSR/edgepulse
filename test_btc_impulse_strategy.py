import tempfile
import time
import unittest
from pathlib import Path

from btc_impulse_strategy import BtcImpulseDetector, BtcImpulseOutcomeTracker
from event_store import EventStore


def make_context(prices, now_ms, volumes=None):
    volumes = volumes or [10.0 for _ in prices]
    timestamps = [
        now_ms - (len(prices) - index - 1) * 60_000
        for index in range(len(prices))
    ]
    return {
        "realtime": {
            "last_price": prices[-1],
            "last_update": now_ms,
            "bid_depth": 1000.0,
            "ask_depth": 1000.0,
        },
        "prices": prices,
        "closes": prices,
        "highs": prices,
        "lows": prices,
        "volumes": volumes,
        "timestamps": timestamps,
    }


class TestBtcImpulseStrategy(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.store = EventStore(str(Path(self.tmpdir.name) / "events.db"))

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_creates_btc_impulse_event_alt_snapshots_and_basket(self):
        now_ms = time.time() * 1000
        contexts = {
            "BTCUSDT": make_context([100.0 for _ in range(20)] + [101.2], now_ms),
            "SOLUSDT": make_context([50.0 for _ in range(20)] + [53.0], now_ms),
            "ETHUSDT": make_context([200.0 for _ in range(20)] + [205.0], now_ms),
        }

        event = BtcImpulseDetector(self.store).maybe_create_event(
            contexts, ["BTCUSDT", "SOLUSDT", "ETHUSDT"]
        )

        self.assertIsNotNone(event)
        self.assertEqual(event["market_regime"], "BTC_UP_IMPULSE")
        recent = self.store.get_recent_btc_impulse_events(1)[0]
        self.assertEqual(len(recent["alt_outcomes"]), 2)
        self.assertEqual(recent["baskets"][0]["strategy_name"], "equal_weight_excess")
        self.assertIn("SOLUSDT", recent["baskets"][0]["basket_candidates"])

    def test_tracks_alt_and_basket_outcomes(self):
        now_ms = time.time() * 1000
        base_contexts = {
            "BTCUSDT": make_context([100.0 for _ in range(20)] + [101.2], now_ms),
            "SOLUSDT": make_context([50.0 for _ in range(20)] + [53.0], now_ms),
            "ETHUSDT": make_context([200.0 for _ in range(20)] + [210.0], now_ms),
        }
        event = BtcImpulseDetector(self.store).maybe_create_event(
            base_contexts, ["BTCUSDT", "SOLUSDT", "ETHUSDT"]
        )
        self.assertIsNotNone(event)

        future_now_ms = now_ms + 61 * 60_000
        future_contexts = {
            "SOLUSDT": make_context([53.0] + [58.3 for _ in range(60)], future_now_ms),
            "ETHUSDT": make_context([210.0] + [220.5 for _ in range(60)], future_now_ms),
        }

        completed = BtcImpulseOutcomeTracker(self.store).process_event(
            self.store.get_pending_btc_impulse_events()[0], future_contexts
        )

        self.assertTrue(completed)
        recent = self.store.get_recent_btc_impulse_events(1)[0]
        self.assertEqual(recent["status"], "COMPLETED")
        sol = [row for row in recent["alt_outcomes"] if row["symbol"] == "SOLUSDT"][0]
        self.assertAlmostEqual(sol["return_60m"], 10.0, places=2)
        self.assertEqual(recent["baskets"][0]["status"], "COMPLETED")
        self.assertIsNotNone(recent["baskets"][0]["basket_return_60m"])


if __name__ == "__main__":
    unittest.main()
