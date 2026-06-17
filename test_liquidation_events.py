import tempfile
import time
import unittest
from pathlib import Path

from event_store import EventStore
from liquidation_events import (
    LiquidationBurstAggregator,
    LiquidationBurstStatsEngine,
    LiquidationDecisionOutcomeTracker,
    LiquidationEventDetector,
    LiquidationOutcomeTracker,
    LiquidationStatsEngine,
)


def make_context(prices, volumes=None, current_price=None, timestamps=None):
    volumes = volumes or [10.0 for _ in prices]
    now_ms = time.time() * 1000
    timestamps = timestamps or [
        now_ms - (len(prices) - index - 1) * 60_000
        for index in range(len(prices))
    ]
    return {
        "realtime": {
            "last_price": current_price if current_price is not None else prices[-1],
            "last_update": now_ms,
            "minute_vol": volumes[-1],
            "bid_depth": 500_000,
            "ask_depth": 250_000,
            "open_interest": 1_000_000,
        },
        "prices": prices,
        "volumes": volumes,
        "open_interests": [900_000 for _ in prices[:-1]] + [1_000_000],
        "timestamps": timestamps,
        "quality": {"is_usable": True},
    }


class TestLiquidationEvents(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.store = EventStore(str(Path(self.tmpdir.name) / "events.db"))

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_liquidation_burst_stats_rebuild_handles_sqlite_rows(self):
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
                "vwap_liq_price": 100.0,
                "price_at_start": 99.0,
                "price_at_end": 101.0,
                "price_change_during_burst_pct": 2.0,
                "event_price": 101.0,
                "status": "COMPLETED",
            }
        )
        self.store.upsert_liquidation_burst_outcome(
            burst_id,
            {
                "symbol": "BTCUSDT",
                "window_minutes": 5,
                "entry_price": 101.0,
                "end_price": 103.0,
                "return_pct": 1.98,
                "mfe_pct": 2.2,
                "mae_pct": -0.4,
                "outcome_type": "CONTINUATION",
                "completed_at_ms": now_ms,
                "created_at_ms": now_ms,
            },
        )

        groups = LiquidationBurstStatsEngine(self.store).rebuild()

        self.assertGreater(groups, 0)

    def test_detector_creates_short_squeeze_event_and_blocks_duplicate(self):
        detector = LiquidationEventDetector(self.store)
        prices = [100.0 for _ in range(70)] + [101, 102, 103, 104, 105, 106]
        volumes = [10.0 for _ in range(70)] + [40, 40, 40, 40, 40, 40]
        liquidation_context = {
            "long_liq_usd": 500_000,
            "short_liq_usd": 2_000_000,
            "event_count": 12,
        }

        event = detector.maybe_create_event(
            "TESTUSDT",
            make_context(prices, volumes),
            liquidation_context,
            {
                "market_cap": 2_000_000_000,
                "cmc_rank": 42,
                "volume_24h": 100_000_000,
                "percent_change_24h": 4.2,
                "circulating_supply": 1_000_000_000,
                "market_cap_bucket": "1-10b",
            },
            make_context([100.0 for _ in prices]),
        )

        self.assertIsNotNone(event)
        self.assertEqual(event["direction"], "SHORT_SQUEEZE")
        self.assertEqual(event["total_liq_usd_5m"], 2_500_000)
        self.assertEqual(event["liq_size_bucket"], "1m-5m")
        self.assertEqual(event["market_cap_bucket"], "1-10b")
        self.assertEqual(event["cmc_rank"], 42)
        self.assertEqual(event["liq_imbalance_bucket"], "3-5x")
        self.assertGreater(event["volume_depth_ratio"], 0)
        self.assertIn(event["exhaustion_state"], {"LOW", "MEDIUM", "HIGH"})
        self.assertGreater(event["exhaustion_score"], 0)
        self.assertEqual(event["relative_strength_state"], "LEADER")

        duplicate = detector.maybe_create_event(
            "TESTUSDT", make_context(prices, volumes), liquidation_context
        )
        self.assertIsNone(duplicate)

    def test_detector_blocks_unconfirmed_liquidation_pressure(self):
        detector = LiquidationEventDetector(self.store)
        prices = [106.0, 105, 104, 103, 102, 101, 100]
        event = detector.maybe_create_event(
            "TESTUSDT",
            make_context(prices),
            {"long_liq_usd": 500_000, "short_liq_usd": 2_000_000},
        )
        self.assertIsNone(event)

    def test_outcome_tracker_completes_short_squeeze(self):
        event_timestamp_ms = time.time() * 1000 - 121 * 60_000
        event_id = self.store.insert_liquidation_event(
            {
                "symbol": "TESTUSDT",
                "timestamp_ms": event_timestamp_ms,
                "direction": "SHORT_SQUEEZE",
                "event_price": 100.0,
                "liq_size_bucket": "1m-5m",
                "liq_imbalance_bucket": "3-5x",
                "price_move_bucket": "2-4%",
                "volume_bucket": "3-5x",
                "oi_bucket": "flat",
            }
        )
        event = self.store.get_pending_liquidation_events()[0]
        prices = (
            [100.0]
            + [102.0 for _ in range(28)]
            + [97.0]
            + [103.0 for _ in range(30)]
            + [108.0 for _ in range(60)]
            + [104.0]
        )
        timestamps = [
            event_timestamp_ms + index * 60_000 for index in range(len(prices))
        ]

        completed = LiquidationOutcomeTracker(self.store).process_event(
            event, make_context(prices, timestamps=timestamps)
        )

        self.assertTrue(completed)
        stored = self.store.get_pending_liquidation_events()
        self.assertEqual(stored, [])
        recent = self.store.get_recent_liquidation_events(1)[0]
        self.assertEqual(recent["price_after_5m"], 102.0)

    def test_decision_outcome_tracker_scores_short_trade(self):
        tracker = LiquidationDecisionOutcomeTracker(self.store)
        decision_ts = time.time() * 1000 - 61 * 60_000
        event_id = self.store.insert_liquidation_event(
            {
                "symbol": "TESTUSDT",
                "timestamp_ms": decision_ts,
                "direction": "LONG_FLUSH",
                "event_price": 100.0,
            }
        )
        decision_id = self.store.insert_liquidation_decision(
            {
                "id": event_id,
                "symbol": "TESTUSDT",
                "timestamp_ms": decision_ts,
                "event_price": 100.0,
            },
            {
                "signal": "SHORT",
                "mode": "CONTINUATION",
                "confidence": "HIGH",
                "entry_price": 100.0,
            },
        )
        decision = self.store.get_pending_liquidation_decisions()[0]
        prices = [100.0] + [99.0 for _ in range(4)] + [95.0 for _ in range(56)]
        timestamps = [decision_ts + index * 60_000 for index in range(len(prices))]

        completed = tracker.process_decision_outcomes(
            decision, make_context(prices, timestamps=timestamps)
        )
        outcomes = self.store.get_liquidation_decision_outcomes(decision_id)

        self.assertFalse(completed)
        self.assertGreaterEqual(len(outcomes), 3)
        self.assertEqual(outcomes[0]["signal"], "SHORT")
        self.assertEqual(outcomes[0]["outcome_type"], "WIN")
        self.assertGreater(outcomes[0]["return_pct"], 0)

    def test_stats_engine_builds_low_sample_group(self):
        for index in range(10):
            event_id = self.store.insert_liquidation_event(
                {
                    "symbol": f"T{index}",
                    "timestamp_ms": time.time() * 1000,
                    "direction": "SHORT_SQUEEZE",
                    "event_price": 100.0,
                    "liq_size_bucket": "1m-5m",
                    "liq_imbalance_bucket": "3-5x",
                    "price_move_bucket": "2-4%",
                    "volume_bucket": "3-5x",
                    "oi_bucket": "flat",
                    "status": "COMPLETED",
                }
            )
            self.store.upsert_liquidation_outcome(
                event_id,
                {
                    "event_id": event_id,
                    "symbol": f"T{index}",
                    "event_timestamp_ms": time.time() * 1000,
                    "future_return_15m": 2.0,
                    "future_return_60m": 3.0,
                    "max_favorable_60m": 4.0,
                    "max_adverse_60m": -1.0,
                    "mean_reversion_60m": 1.0,
                    "completed_at_ms": time.time() * 1000,
                },
            )

        groups = LiquidationStatsEngine(self.store).rebuild()
        stats = self.store.get_liquidation_stats()

        self.assertEqual(groups, 1)
        self.assertEqual(stats[0]["sample_size"], 10)
        self.assertEqual(stats[0]["prob_continuation_2pct"], 100.0)
        self.assertEqual(stats[0]["bias"], "LOW_SAMPLE")

    def test_similarity_stats_uses_strict_when_sample_is_enough(self):
        for index in range(20):
            event_id = self.store.insert_liquidation_event(
                {
                    "symbol": "BTCUSDT",
                    "timestamp_ms": time.time() * 1000 + index,
                    "direction": "SHORT_SQUEEZE",
                    "event_price": 100.0,
                    "liq_size_bucket": "100k-500k",
                    "liq_imbalance_bucket": "3-5x",
                    "price_move_bucket": "2-4%",
                    "volume_bucket": "3-5x",
                    "oi_bucket": "flat",
                    "market_cap_bucket": "10b+",
                    "status": "COMPLETED",
                }
            )
            self.store.upsert_liquidation_outcome(
                event_id,
                {
                    "event_id": event_id,
                    "symbol": "BTCUSDT",
                    "event_timestamp_ms": time.time() * 1000,
                    "future_return_60m": 2.0,
                    "max_favorable_60m": 2.5,
                    "max_adverse_60m": -0.5,
                    "mean_reversion_60m": 0.5,
                    "completed_at_ms": time.time() * 1000,
                },
            )

        stats = self.store.get_liquidation_similarity_stats(
            {
                "symbol": "BTCUSDT",
                "direction": "SHORT_SQUEEZE",
                "liq_size_bucket": "100k-500k",
                "liq_imbalance_bucket": "3-5x",
                "price_move_bucket": "2-4%",
                "market_cap_bucket": "10b+",
                "volume_bucket": "3-5x",
                "oi_bucket": "flat",
            }
        )

        self.assertEqual(stats["stats_mode"], "strict")
        self.assertEqual(stats["sample_size"], 20)
        self.assertEqual(stats["continuation_probability"], 100.0)
        self.assertEqual(stats["edge_ratio"], 4.0)
        self.assertEqual(stats["expected_reward_risk"], 5.0)

    def test_burst_aggregator_groups_prints_inside_idle_timeout(self):
        aggregator = LiquidationBurstAggregator(
            idle_timeout_seconds=15,
            max_lifetime_seconds=60,
            cooldown_seconds=60,
            min_total_usd=100,
        )
        base = time.time() * 1000

        self.assertEqual(
            aggregator.add_print(
                {
                    "symbol": "BTCUSDT",
                    "direction": "SHORT_SQUEEZE",
                    "position_side": "Sell",
                    "ts_ms": base,
                    "price": 100.0,
                    "qty": 1.0,
                    "usd_notional": 100.0,
                }
            ),
            [],
        )
        self.assertEqual(
            aggregator.add_print(
                {
                    "symbol": "BTCUSDT",
                    "direction": "SHORT_SQUEEZE",
                    "position_side": "Sell",
                    "ts_ms": base + 10_000,
                    "price": 102.0,
                    "qty": 2.0,
                    "usd_notional": 200.0,
                }
            ),
            [],
        )

        closed = aggregator.flush_expired(base + 26_000)

        self.assertEqual(len(closed), 1)
        burst = closed[0]
        self.assertEqual(burst["event_count"], 2)
        self.assertEqual(burst["total_liq_usd"], 300.0)
        self.assertEqual(burst["max_single_liq_usd"], 200.0)
        self.assertAlmostEqual(burst["vwap_liq_price"], 101.3333333333)
        self.assertEqual(burst["price_at_start"], 100.0)
        self.assertEqual(burst["price_at_end"], 102.0)

    def test_burst_aggregator_separates_symbols_and_directions(self):
        aggregator = LiquidationBurstAggregator(
            idle_timeout_seconds=15,
            max_lifetime_seconds=60,
            cooldown_seconds=60,
            min_total_usd=1,
        )
        base = time.time() * 1000
        prints = [
            ("BTCUSDT", "SHORT_SQUEEZE", "Sell", 100.0),
            ("BTCUSDT", "LONG_FLUSH", "Buy", 99.0),
            ("ETHUSDT", "SHORT_SQUEEZE", "Sell", 50.0),
        ]
        for index, (symbol, direction, side, price) in enumerate(prints):
            aggregator.add_print(
                {
                    "symbol": symbol,
                    "direction": direction,
                    "position_side": side,
                    "ts_ms": base + index,
                    "price": price,
                    "qty": 1.0,
                    "usd_notional": 10.0,
                }
            )

        closed = aggregator.close_all()
        keys = {(burst["symbol"], burst["direction"]) for burst in closed}

        self.assertEqual(len(closed), 3)
        self.assertEqual(
            keys,
            {
                ("BTCUSDT", "SHORT_SQUEEZE"),
                ("BTCUSDT", "LONG_FLUSH"),
                ("ETHUSDT", "SHORT_SQUEEZE"),
            },
        )

    def test_burst_aggregator_marks_correlated_child_after_max_lifetime(self):
        aggregator = LiquidationBurstAggregator(
            idle_timeout_seconds=15,
            max_lifetime_seconds=60,
            cooldown_seconds=60,
            min_total_usd=1,
        )
        base = time.time() * 1000
        aggregator.add_print(
            {
                "symbol": "BTCUSDT",
                "direction": "SHORT_SQUEEZE",
                "position_side": "Sell",
                "ts_ms": base,
                "price": 100.0,
                "qty": 1.0,
                "usd_notional": 10.0,
            }
        )
        first_closed = aggregator.add_print(
            {
                "symbol": "BTCUSDT",
                "direction": "SHORT_SQUEEZE",
                "position_side": "Sell",
                "ts_ms": base + 61_000,
                "price": 103.0,
                "qty": 1.0,
                "usd_notional": 10.0,
            }
        )
        second_closed = aggregator.flush_expired(base + 77_000)

        self.assertEqual(len(first_closed), 1)
        self.assertEqual(first_closed[0]["is_correlated_child"], 0)
        self.assertEqual(len(second_closed), 1)
        self.assertEqual(second_closed[0]["is_correlated_child"], 1)


if __name__ == "__main__":
    unittest.main()
