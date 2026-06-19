import tempfile
import time
import unittest
from pathlib import Path

from event_store import EventStore
from statistical_events import EventDetector, OutcomeTracker, StatsEngine


def make_context(prices, volumes=None, last_price=None, timestamps=None, quality=None):
    volumes = volumes or [10.0 for _ in prices]
    now_ms = time.time() * 1000
    timestamps = timestamps or [
        now_ms - (len(prices) - index - 1) * 60 * 1000 for index in range(len(prices))
    ]
    context = {
        "realtime": {
            "last_price": last_price if last_price is not None else prices[-1],
            "last_update": time.time() * 1000,
        },
        "prices": prices,
        "closes": prices,
        "highs": prices,
        "lows": prices,
        "volumes": volumes,
        "open_interests": [0.0 for _ in prices],
        "timestamps": timestamps,
    }
    if quality is not None:
        context["quality"] = quality
    return context


class TestStatisticalEvents(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.store = EventStore(str(Path(self.tmpdir.name) / "events.db"))

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_detector_creates_up_impulse_and_blocks_duplicate(self):
        detector = EventDetector(self.store)
        prices = [100.0 for _ in range(70)] + [101, 102, 103, 104, 105, 106.5]
        volumes = [10.0 for _ in range(70)] + [40, 40, 40, 40, 40, 40]
        event = detector.maybe_create_event(
            "TESTUSDT",
            make_context(
                prices,
                volumes,
                quality={
                    "is_usable": True,
                    "skip_reasons": [],
                    "history_points": len(prices),
                    "history_gap_count": 0,
                    "last_update_age_ms": 100,
                    "history_latest_age_ms": 100,
                },
            ),
        )

        self.assertIsNotNone(event)
        self.assertEqual(event["direction"], "UP_IMPULSE")
        self.assertGreaterEqual(event["price_change_15m"], 6)
        self.assertGreaterEqual(event["volume_ratio_60m"], 1.5)
        self.assertEqual(event["data_quality_is_usable"], 1)
        self.assertEqual(event["data_quality_history_points"], len(prices))

        duplicate = detector.maybe_create_event(
            "TESTUSDT", make_context(prices, volumes)
        )
        self.assertIsNone(duplicate)

    def test_detector_ignores_small_move(self):
        detector = EventDetector(self.store)
        prices = [100.0 for _ in range(80)] + [104.0]
        volumes = [20.0 for _ in prices]
        event = detector.maybe_create_event("TESTUSDT", make_context(prices, volumes))
        self.assertIsNone(event)

    def test_outcome_tracker_completes_event(self):
        event_timestamp_ms = time.time() * 1000 - 121 * 60 * 1000
        self.store.insert_event(
            {
                "symbol": "TESTUSDT",
                "timestamp_ms": event_timestamp_ms,
                "direction": "UP_IMPULSE",
                "current_price": 100.0,
                "volume_bucket": "2-3x",
                "vwap_bucket": "1-2%",
                "oi_bucket": "flat",
                "oi_price_regime": "neutral",
            }
        )
        event = self.store.get_pending_events()[0]
        prices = (
            [100.0]
            + [102.0 for _ in range(28)]
            + [96.0]
            + [102.0 for _ in range(30)]
            + [108.0 for _ in range(60)]
            + [102.0]
        )
        timestamps = [
            event_timestamp_ms + index * 60 * 1000 for index in range(len(prices))
        ]

        completed = OutcomeTracker(self.store).process_event(
            event,
            make_context(
                prices,
                timestamps=timestamps,
                quality={
                    "is_usable": True,
                    "skip_reasons": [],
                    "history_points": len(prices),
                    "history_gap_count": 0,
                    "last_update_age_ms": 50,
                    "history_latest_age_ms": 50,
                },
            ),
        )

        self.assertTrue(completed)
        recent = self.store.get_recent_events(1)[0]
        self.assertEqual(recent["status"], "COMPLETED")
        self.assertEqual(recent["future_return_5m"], 2.0)
        self.assertEqual(recent["future_return_15m"], 2.0)
        self.assertEqual(recent["future_return_30m"], -4.0)
        self.assertEqual(recent["future_return_60m"], 2.0)
        self.assertEqual(recent["max_favorable_5m"], 2.0)
        self.assertEqual(recent["max_adverse_15m"], 0.0)
        self.assertEqual(recent["pullback_or_bounce_30m"], 4.0)
        self.assertEqual(recent["max_adverse_60m"], -4.0)
        self.assertEqual(recent["pullback_or_bounce_60m"], 4.0)
        self.assertEqual(recent["outcome_data_quality_is_usable"], 1)
        self.assertEqual(recent["outcome_data_quality_history_points"], len(prices))

    def test_stats_engine_probability_and_low_sample(self):
        for index in range(10):
            event_id = self.store.insert_event(
                {
                    "symbol": f"T{index}",
                    "timestamp_ms": time.time() * 1000,
                    "direction": "UP_IMPULSE",
                    "current_price": 100.0,
                    "volume_bucket": "2-3x",
                    "vwap_bucket": "1-2%",
                    "oi_bucket": "flat",
                    "oi_price_regime": "neutral",
                    "status": "COMPLETED",
                }
            )
            pullback = 4.0 if index < 6 else 1.0
            self.store.upsert_outcome(
                event_id,
                {
                    "event_id": event_id,
                    "symbol": f"T{index}",
                    "event_timestamp_ms": time.time() * 1000,
                    "future_return_30m": -1.0,
                    "future_return_60m": -2.0,
                    "future_return_120m": -2.5,
                    "max_favorable_60m": 1.0,
                    "max_adverse_60m": -pullback,
                    "pullback_or_bounce_60m": pullback,
                    "completed_at_ms": time.time() * 1000,
                },
            )

        groups = StatsEngine(self.store).rebuild()
        stats = self.store.get_stats()

        self.assertEqual(groups, 1)
        self.assertEqual(stats[0]["sample_size"], 10)
        self.assertEqual(stats[0]["prob_pullback_or_bounce_3pct"], 60.0)
        self.assertEqual(stats[0]["bias"], "LOW_SAMPLE")


if __name__ == "__main__":
    unittest.main()
