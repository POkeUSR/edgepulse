import tempfile
import time
import unittest
from pathlib import Path

from event_store import EventStore


class TestEventStoreBurstSchema(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.store = EventStore(str(Path(self.tmpdir.name) / "events.db"))

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_burst_tables_are_created(self):
        with self.store.connect() as conn:
            tables = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                ).fetchall()
            }

        self.assertIn("raw_liquidation_prints", tables)
        self.assertIn("liquidation_bursts", tables)
        self.assertIn("liquidation_burst_outcomes", tables)
        self.assertIn("liquidation_burst_stats", tables)

    def test_migration_checksum_matches_raw_prints_to_bursts(self):
        now_ms = time.time() * 1000
        self.store.insert_raw_liquidation_print(
            {
                "symbol": "BTCUSDT",
                "ts_ms": now_ms,
                "position_side": "Sell",
                "direction": "SHORT_SQUEEZE",
                "price": 100.0,
                "qty": 1.0,
                "usd_notional": 100.0,
                "source": "migration",
            }
        )
        self.store.insert_raw_liquidation_print(
            {
                "symbol": "BTCUSDT",
                "ts_ms": now_ms + 1000,
                "position_side": "Sell",
                "direction": "SHORT_SQUEEZE",
                "price": 101.0,
                "qty": 2.0,
                "usd_notional": 200.0,
                "source": "migration",
            }
        )
        self.store.insert_liquidation_burst(
            {
                "symbol": "BTCUSDT",
                "direction": "SHORT_SQUEEZE",
                "position_side": "Sell",
                "burst_start_ts_ms": now_ms,
                "burst_end_ts_ms": now_ms + 1000,
                "duration_ms": 1000,
                "event_count": 2,
                "total_liq_usd": 300.0,
                "max_single_liq_usd": 200.0,
                "vwap_liq_price": 100.6666666667,
                "price_at_start": 100.0,
                "price_at_end": 101.0,
                "price_change_during_burst_pct": 1.0,
                "event_price": 101.0,
                "source": "migration",
            }
        )

        audit = self.store.liquidation_burst_migration_audit("migration")

        self.assertTrue(audit["checksum_ok"])
        self.assertEqual(audit["raw_count"], 2)
        self.assertEqual(audit["burst_count"], 1)
        self.assertEqual(audit["notional_diff"], 0.0)

    def test_migration_checksum_detects_mismatch(self):
        now_ms = time.time() * 1000
        self.store.insert_raw_liquidation_print(
            {
                "symbol": "BTCUSDT",
                "ts_ms": now_ms,
                "position_side": "Sell",
                "direction": "SHORT_SQUEEZE",
                "price": 100.0,
                "qty": 1.0,
                "usd_notional": 100.0,
                "source": "migration",
            }
        )
        self.store.insert_liquidation_burst(
            {
                "symbol": "BTCUSDT",
                "direction": "SHORT_SQUEEZE",
                "position_side": "Sell",
                "burst_start_ts_ms": now_ms,
                "burst_end_ts_ms": now_ms,
                "duration_ms": 0,
                "event_count": 1,
                "total_liq_usd": 99.0,
                "max_single_liq_usd": 99.0,
                "vwap_liq_price": 100.0,
                "price_at_start": 100.0,
                "price_at_end": 100.0,
                "price_change_during_burst_pct": 0.0,
                "event_price": 100.0,
                "source": "migration",
            }
        )

        audit = self.store.liquidation_burst_migration_audit("migration")

        self.assertFalse(audit["checksum_ok"])
        self.assertEqual(audit["notional_diff"], 1.0)


if __name__ == "__main__":
    unittest.main()
