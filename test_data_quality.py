import time
import unittest

from data_quality import assess_context_quality, assess_history_timestamps


def make_context(now_ms, prices=None, volumes=None, timestamps=None, last_update=None):
    prices = prices or [100.0, 101.0, 102.0]
    volumes = volumes or [10.0 for _ in prices]
    timestamps = timestamps or [
        now_ms - (len(prices) - index - 1) * 60_000
        for index in range(len(prices))
    ]
    return {
        "realtime": {
            "last_price": prices[-1],
            "last_update": last_update if last_update is not None else now_ms,
            "bid_depth": 1000.0,
            "ask_depth": 1200.0,
        },
        "prices": prices,
        "volumes": volumes,
        "timestamps": timestamps,
    }


class TestDataQuality(unittest.TestCase):
    def test_fresh_aligned_context_is_usable(self):
        now_ms = time.time() * 1000
        report = assess_context_quality("TESTUSDT", make_context(now_ms), now_ms=now_ms)

        self.assertTrue(report["is_usable"])
        self.assertTrue(report["history_fresh"])
        self.assertTrue(report["history_lengths_aligned"])
        self.assertTrue(report["has_depth"])
        self.assertEqual(report["skip_reasons"], [])

    def test_detects_history_gap(self):
        now_ms = time.time() * 1000
        timestamps = [now_ms - 360_000, now_ms - 60_000, now_ms]
        report = assess_context_quality(
            "TESTUSDT",
            make_context(now_ms, timestamps=timestamps),
            now_ms=now_ms,
        )

        self.assertFalse(report["is_usable"])
        self.assertEqual(report["history_gap_count"], 1)
        self.assertIn("history_gapped", report["skip_reasons"])

    def test_ignores_old_gap_outside_recent_window(self):
        now_ms = time.time() * 1000
        timestamps = [now_ms - 20 * 60_000, now_ms - 16 * 60_000]
        timestamps.extend(
            now_ms - (9 - index) * 60_000
            for index in range(10)
        )
        prices = [100.0 + index for index in range(len(timestamps))]
        report = assess_context_quality(
            "TESTUSDT",
            make_context(now_ms, prices=prices, timestamps=timestamps),
            now_ms=now_ms,
        )

        self.assertTrue(report["is_usable"])
        self.assertEqual(report["history_gap_count"], 0)
        self.assertNotIn("history_gapped", report["skip_reasons"])

    def test_detects_misaligned_history(self):
        now_ms = time.time() * 1000
        context = make_context(now_ms, prices=[100.0, 101.0, 102.0])
        context["volumes"] = [10.0, 10.0]

        report = assess_context_quality("TESTUSDT", context, now_ms=now_ms)

        self.assertFalse(report["is_usable"])
        self.assertFalse(report["history_lengths_aligned"])
        self.assertIn("history_lengths_misaligned", report["skip_reasons"])

    def test_detects_stale_realtime(self):
        now_ms = time.time() * 1000
        report = assess_context_quality(
            "TESTUSDT",
            make_context(now_ms, last_update=now_ms - 10 * 60_000),
            now_ms=now_ms,
        )

        self.assertFalse(report["is_usable"])
        self.assertIn("realtime_stale", report["skip_reasons"])

    def test_timestamp_report_keeps_super_alert_status_names(self):
        now_ms = time.time() * 1000
        report = assess_history_timestamps([now_ms - 60_000, now_ms], 2, now_ms)

        self.assertEqual(report["status"], "fresh")
        self.assertEqual(report["gap_count"], 0)
        self.assertEqual(report["latest_age_minutes"], 0.0)


if __name__ == "__main__":
    unittest.main()
