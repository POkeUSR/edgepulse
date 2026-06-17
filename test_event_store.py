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
        self.assertIn("liquidation_decisions", tables)
        self.assertIn("liquidation_decision_outcomes", tables)

    def test_insert_liquidation_decision(self):
        now_ms = time.time() * 1000
        event_id = self.store.insert_liquidation_event(
            {
                "symbol": "BTCUSDT",
                "timestamp_ms": now_ms,
                "direction": "SHORT_SQUEEZE",
                "event_price": 100.0,
                "exhaustion_score": 80,
                "exhaustion_state": "HIGH",
                "relative_strength_value": 0.02,
                "relative_strength_state": "LEADER",
            }
        )
        event = {
            "id": event_id,
            "symbol": "BTCUSDT",
            "timestamp_ms": now_ms,
            "event_price": 100.0,
            "exhaustion_score": 80,
            "exhaustion_state": "HIGH",
            "relative_strength_value": 0.02,
            "relative_strength_state": "LEADER",
        }
        decision_id = self.store.insert_liquidation_decision(
            event,
            {
                "signal": "LONG",
                "mode": "CONTINUATION",
                "confidence": "HIGH",
                "edge_score": 72.5,
                "entry_price": 100.0,
                "expected_window": "60m",
                "sample_size": 30,
                "stats_mode": "strict",
                "continuation_probability": 70,
                "mean_reversion_probability": 20,
                "risk_notes": ["test"],
            },
        )

        decisions = self.store.get_recent_liquidation_decisions()

        self.assertGreater(decision_id, 0)
        self.assertEqual(decisions[0]["signal"], "LONG")
        self.assertEqual(decisions[0]["exhaustion_state"], "HIGH")
        self.assertEqual(decisions[0]["relative_strength_state"], "LEADER")

    def test_upsert_liquidation_burst_outcome_defaults_created_at(self):
        now_ms = time.time() * 1000
        burst_id = self.store.insert_liquidation_burst(
            {
                "symbol": "BTCUSDT",
                "direction": "SHORT_SQUEEZE",
                "position_side": "Sell",
                "burst_start_ts_ms": now_ms - 60_000,
                "burst_end_ts_ms": now_ms,
                "duration_ms": 60_000,
                "event_count": 3,
                "total_liq_usd": 100_000,
                "max_single_liq_usd": 50_000,
                "event_price": 100.0,
            }
        )

        self.store.upsert_liquidation_burst_outcome(
            burst_id,
            {
                "symbol": "BTCUSDT",
                "window_minutes": 5,
                "entry_price": 100.0,
                "end_price": 102.0,
                "return_pct": 2.0,
                "mfe_pct": 2.5,
                "mae_pct": -0.5,
                "outcome_type": "CONTINUATION",
                "completed_at_ms": now_ms,
            },
        )

        outcomes = self.store.get_liquidation_burst_outcomes(burst_id)

        self.assertEqual(len(outcomes), 1)
        self.assertIsNotNone(outcomes[0]["created_at_ms"])

    def test_upsert_liquidation_decision_outcome(self):
        now_ms = time.time() * 1000
        event_id = self.store.insert_liquidation_event(
            {
                "symbol": "BTCUSDT",
                "timestamp_ms": now_ms,
                "direction": "SHORT_SQUEEZE",
                "event_price": 100.0,
            }
        )
        decision_id = self.store.insert_liquidation_decision(
            {
                "id": event_id,
                "symbol": "BTCUSDT",
                "timestamp_ms": now_ms,
                "event_price": 100.0,
            },
            {
                "signal": "LONG",
                "mode": "CONTINUATION",
                "confidence": "HIGH",
                "entry_price": 100.0,
            },
        )

        self.store.upsert_liquidation_decision_outcome(
            decision_id,
            {
                "decision_id": decision_id,
                "event_id": event_id,
                "symbol": "BTCUSDT",
                "signal": "LONG",
                "window_minutes": 5,
                "entry_price": 100.0,
                "end_price": 102.0,
                "price_return_pct": 2.0,
                "return_pct": 2.0,
                "mfe_pct": 2.5,
                "mae_pct": -0.5,
                "outcome_type": "WIN",
                "completed_at_ms": now_ms,
                "created_at_ms": now_ms,
            },
        )

        outcomes = self.store.get_liquidation_decision_outcomes(decision_id)

        self.assertEqual(len(outcomes), 1)
        self.assertEqual(outcomes[0]["outcome_type"], "WIN")
        self.assertEqual(outcomes[0]["window_minutes"], 5)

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
