import unittest

import config


class TestConfig(unittest.TestCase):
    def test_symbols(self):
        """Validate the symbol list type, contents, and Bybit format."""
        self.assertIsInstance(config.SYMBOLS, list)
        # Verify that the list is not empty.
        self.assertGreater(len(config.SYMBOLS), 0, "SYMBOLS must not be empty")

        for symbol in config.SYMBOLS:
            self.assertIsInstance(symbol, str)
            self.assertGreater(len(symbol), 0)
            # Important for Bybit: the symbol should use a supported quote asset.
            self.assertTrue(
                symbol.endswith(("USDT", "USDC", "BTC")),
                f"Symbol {symbol} has an invalid format. Expected USDT, USDC, or BTC suffix.",
            )

    def test_scoring_weights(self):
        """Validate scoring weight structure and values."""
        weights = config.SCORING_WEIGHTS
        self.assertIsInstance(weights, dict)

        expected_keys = ["z_score", "relative_strength", "absorption", "squeeze"]
        self.assertEqual(set(weights.keys()), set(expected_keys))

        # Weight sum must equal 1.0 (100%).
        total = sum(weights.values())
        self.assertAlmostEqual(
            total,
            1.0,
            places=5,
            msg="SCORING_WEIGHTS must sum to 1.0",
        )

        for value in weights.values():
            self.assertIsInstance(value, float)
            self.assertGreaterEqual(value, 0.0)
            self.assertLessEqual(value, 1.0)

    def test_beta_coefficient_thresholds(self):
        """Validate beta coefficient thresholds."""
        thresh = config.BETA_COEFFICIENT_THRESHOLDS
        self.assertIsInstance(thresh, dict)

        expected_keys = [
            "decoupling_high",
            "decoupling_low",
            "neutral_high",
            "neutral_low",
        ]
        self.assertEqual(set(thresh.keys()), set(expected_keys))

        for value in thresh.values():
            self.assertIsInstance(value, float)
            self.assertGreater(value, 0)

        # Logical check for the value hierarchy.
        self.assertGreater(thresh["decoupling_high"], thresh["neutral_high"])
        self.assertGreater(thresh["neutral_high"], thresh["neutral_low"])
        self.assertGreater(thresh["neutral_low"], thresh["decoupling_low"])

    def test_redis_settings(self):
        """Validate Redis settings."""
        self.assertIsInstance(config.REDIS_HOST, str)
        self.assertIsInstance(config.REDIS_PORT, int)
        self.assertGreater(config.REDIS_PORT, 0)
        self.assertLess(config.REDIS_PORT, 65536)
        self.assertIsInstance(config.REDIS_DB, int)
        self.assertGreaterEqual(config.REDIS_DB, 0)
        # Password can be either a string or None.
        self.assertTrue(isinstance(config.REDIS_PASSWORD, (str, type(None))))

    def test_bybit_api_settings(self):
        """Validate Bybit API settings."""
        # Keys can be None if they are not set in env, or strings.
        self.assertTrue(isinstance(config.BYBIT_API_KEY, (str, type(None))))
        self.assertTrue(isinstance(config.BYBIT_API_SECRET, (str, type(None))))
        self.assertIsInstance(config.BYBIT_TESTNET, bool)

    def test_logging_settings(self):
        """Validate logging settings."""
        self.assertIsInstance(config.LOG_LEVEL, str)
        self.assertIn(
            config.LOG_LEVEL, ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
        )
        self.assertIsInstance(config.LOG_FORMAT, str)
        self.assertIsInstance(config.LOG_FILE, str)
        self.assertTrue(config.LOG_FILE.endswith(".log"))

    def test_super_alert_settings(self):
        """Validate super alert settings."""
        self.assertIsInstance(config.SUPER_ALERT_ENABLED, bool)
        self.assertIsInstance(config.SUPER_ALERT_CHANGE_PCT, float)
        self.assertGreater(config.SUPER_ALERT_CHANGE_PCT, 0)
        self.assertIsInstance(config.SUPER_ALERT_WINDOW_MINUTES, int)
        self.assertGreaterEqual(config.SUPER_ALERT_WINDOW_MINUTES, 2)
        self.assertIsInstance(config.SUPER_ALERT_COOLDOWN_MINUTES, int)
        self.assertGreater(config.SUPER_ALERT_COOLDOWN_MINUTES, 0)


if __name__ == "__main__":
    unittest.main()
