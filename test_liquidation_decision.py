import unittest

from liquidation_decision import decide_liquidation_signal


class TestLiquidationDecision(unittest.TestCase):
    def test_short_squeeze_continuation_is_buy(self):
        decision = decide_liquidation_signal(
            {"direction": "SHORT_SQUEEZE", "total_liq_usd_5m": 1_000_000},
            {"sample_size": 60, "continuation_probability": 70, "mean_reversion_probability": 20},
        )

        self.assertEqual(decision["signal"], "BUY")
        self.assertEqual(decision["bias"], "CONTINUATION")
        self.assertEqual(decision["confidence"], "HIGH")

    def test_long_flush_continuation_is_sell(self):
        decision = decide_liquidation_signal(
            {"direction": "LONG_FLUSH", "total_liq_usd_5m": 1_000_000},
            {"sample_size": 60, "continuation_probability": 70, "mean_reversion_probability": 20},
        )

        self.assertEqual(decision["signal"], "SELL")
        self.assertEqual(decision["bias"], "CONTINUATION")

    def test_low_sample_is_watch(self):
        decision = decide_liquidation_signal(
            {"direction": "SHORT_SQUEEZE", "total_liq_usd_5m": 5_000_000},
            {"sample_size": 10, "continuation_probability": 90, "mean_reversion_probability": 0},
        )

        self.assertEqual(decision["signal"], "WATCH")
        self.assertEqual(decision["bias"], "LOW_SAMPLE")
        self.assertEqual(decision["confidence"], "LOW")


if __name__ == "__main__":
    unittest.main()
