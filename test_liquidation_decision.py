import unittest

from liquidation_decision import decide_liquidation_signal


class TestLiquidationDecision(unittest.TestCase):
    def test_short_squeeze_continuation_is_long(self):
        decision = decide_liquidation_signal(
            {"direction": "SHORT_SQUEEZE", "total_liq_usd_5m": 1_000_000},
            {
                "sample_size": 60,
                "stats_mode": "strict",
                "continuation_probability": 70,
                "mean_reversion_probability": 20,
                "median_return_60m": 1.5,
                "avg_max_adverse_60m": -0.5,
                "avg_max_favorable_60m": 2.0,
            },
        )

        self.assertEqual(decision["signal"], "LONG")
        self.assertEqual(decision["mode"], "CONTINUATION")
        self.assertEqual(decision["confidence"], "HIGH")
        self.assertGreater(decision["edge_score"], 0)

    def test_long_flush_continuation_is_short(self):
        decision = decide_liquidation_signal(
            {"direction": "LONG_FLUSH", "total_liq_usd_5m": 1_000_000},
            {
                "sample_size": 60,
                "continuation_probability": 70,
                "mean_reversion_probability": 20,
                "median_return_60m": -1.5,
                "avg_max_adverse_60m": 0.5,
                "avg_max_favorable_60m": 2.0,
            },
        )

        self.assertEqual(decision["signal"], "SHORT")
        self.assertEqual(decision["mode"], "CONTINUATION")

    def test_low_sample_is_watch(self):
        decision = decide_liquidation_signal(
            {"direction": "SHORT_SQUEEZE", "total_liq_usd_5m": 5_000_000},
            {
                "sample_size": 10,
                "continuation_probability": 90,
                "mean_reversion_probability": 0,
            },
        )

        self.assertEqual(decision["signal"], "WATCH")
        self.assertEqual(decision["mode"], "INSUFFICIENT_HISTORY")
        self.assertEqual(decision["confidence"], "LOW")

    def test_bad_risk_reward_is_watch(self):
        decision = decide_liquidation_signal(
            {"direction": "SHORT_SQUEEZE", "total_liq_usd_5m": 1_000_000},
            {
                "sample_size": 60,
                "continuation_probability": 72,
                "mean_reversion_probability": 10,
                "median_return_60m": 0.3,
                "avg_max_adverse_60m": -1.0,
                "avg_max_favorable_60m": 0.5,
            },
        )

        self.assertEqual(decision["signal"], "WATCH")
        self.assertEqual(decision["mode"], "BAD_RISK_REWARD")
        self.assertTrue(decision["risk_notes"])

    def test_exhaustion_and_relative_strength_are_in_output(self):
        decision = decide_liquidation_signal(
            {
                "symbol": "BTCUSDT",
                "direction": "SHORT_SQUEEZE",
                "event_price": 100.0,
                "exhaustion_score": 85,
                "exhaustion_state": "HIGH",
                "relative_strength_value": -0.02,
                "relative_strength_state": "LAGGARD",
            },
            {
                "sample_size": 60,
                "mean_reversion_probability": 72,
                "continuation_probability": 20,
                "median_return_60m": -1.4,
                "avg_max_adverse_60m": -0.5,
                "avg_max_favorable_60m": 2.0,
            },
        )

        self.assertEqual(decision["signal"], "SHORT")
        self.assertEqual(decision["mode"], "MEAN_REVERSION")
        self.assertEqual(decision["exhaustion_state"], "HIGH")
        self.assertEqual(decision["relative_strength_state"], "LAGGARD")


if __name__ == "__main__":
    unittest.main()
