import argparse
import json
import math
import sys
import time
from pathlib import Path

import redis

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from config import (  # noqa: E402
    EVENT_DB_PATH,
    HISTORY_LIMIT_MINUTES,
    REDIS_DB,
    REDIS_HOST,
    REDIS_PASSWORD,
    REDIS_PORT,
)
from event_store import EventStore  # noqa: E402

DEMO_SYMBOLS = ("XRPUSDT", "SOLUSDT", "DOGEUSDT", "SUIUSDT", "PEPEUSDT")


def now_ms() -> int:
    return int(time.time() * 1000)


def redis_client() -> redis.Redis:
    return redis.Redis(
        host=REDIS_HOST,
        port=REDIS_PORT,
        db=REDIS_DB,
        password=REDIS_PASSWORD,
        decode_responses=True,
    )


def price_series(base: float, change_pct: float, points: int) -> list[float]:
    prices = []
    for index in range(points):
        progress = index / max(points - 1, 1)
        wave = math.sin(progress * math.pi * 4) * 0.0025
        move = (change_pct / 100) * progress
        prices.append(round(base * (1 + move + wave), 8))
    return prices


def seed_redis_history(client: redis.Redis, timestamp_ms: int) -> None:
    points = min(HISTORY_LIMIT_MINUTES, 180)
    scenarios = {
        "XRPUSDT": (0.6035, 6.4, 850_000),
        "SOLUSDT": (151.4, 2.5, 1_900_000),
        "DOGEUSDT": (0.176, 4.1, 720_000),
        "SUIUSDT": (3.18, -5.8, 640_000),
        "PEPEUSDT": (0.0000112, 7.2, 2_400_000),
    }
    pipe = client.pipeline()
    for symbol, (base, change_pct, volume_base) in scenarios.items():
        timestamps = [
            timestamp_ms - (points - 1 - index) * 60_000 for index in range(points)
        ]
        prices = price_series(base, change_pct, points)
        volumes = [
            round(volume_base * (1 + 0.55 * (index / max(points - 1, 1))), 4)
            for index in range(points)
        ]
        highs = [round(price * 1.002, 8) for price in prices]
        lows = [round(price * 0.998, 8) for price in prices]
        quote_volumes = [
            round(price * volume, 4) for price, volume in zip(prices, volumes)
        ]
        open_interests = [
            round(1_000_000 + index * 4_250 + abs(change_pct) * 25_000, 4)
            for index in range(points)
        ]

        for key in (
            f"hist:timestamp:{symbol}",
            f"hist:price:{symbol}",
            f"hist:close:{symbol}",
            f"hist:high:{symbol}",
            f"hist:low:{symbol}",
            f"hist:vol:{symbol}",
            f"hist:quote_vol:{symbol}",
            f"hist:open_interest:{symbol}",
        ):
            pipe.delete(key)

        pipe.rpush(f"hist:timestamp:{symbol}", *timestamps)
        pipe.rpush(f"hist:price:{symbol}", *prices)
        pipe.rpush(f"hist:close:{symbol}", *prices)
        pipe.rpush(f"hist:high:{symbol}", *highs)
        pipe.rpush(f"hist:low:{symbol}", *lows)
        pipe.rpush(f"hist:vol:{symbol}", *volumes)
        pipe.rpush(f"hist:quote_vol:{symbol}", *quote_volumes)
        pipe.rpush(f"hist:open_interest:{symbol}", *open_interests)
        pipe.hset(
            f"realtime:{symbol}",
            mapping={
                "last_price": prices[-1],
                "last_update": timestamp_ms,
                "minute_vol": volumes[-1],
                "total_cvd": round(volumes[-1] * (1 if change_pct >= 0 else -1), 4),
                "bid_depth": round(volume_base * 2.4, 4),
                "ask_depth": round(volume_base * 2.1, 4),
                "open_interest": open_interests[-1],
                "open_interest_update": timestamp_ms,
            },
        )
    pipe.execute()


def demo_alerts(timestamp_ms: int) -> list[dict]:
    return [
        {
            "type": "super_alert",
            "symbol": "XRPUSDT",
            "direction": "UP",
            "price": 0.6421,
            "timestamp": timestamp_ms - 45_000,
            "change_pct": 6.4,
            "window_minutes": 15,
            "reference_price": 0.6035,
            "volume_ratio_60m": 2.7,
            "reasoning": ["PRICE_MOVE_6.4%", "VOLUME_2.7X", "BROKE_LOCAL_HIGH"],
        },
        {
            "type": "super_alert",
            "symbol": "SUIUSDT",
            "direction": "DOWN",
            "price": 2.995,
            "timestamp": timestamp_ms - 75_000,
            "change_pct": 5.8,
            "window_minutes": 15,
            "reference_price": 3.18,
            "volume_ratio_60m": 2.1,
            "reasoning": ["PRICE_MOVE_5.8%", "VOLUME_2.1X", "BROKE_LOCAL_LOW"],
        },
        {
            "type": "liquidation_alert",
            "symbol": "SOLUSDT",
            "direction": "BULLISH",
            "price": 155.2,
            "timestamp": timestamp_ms - 35_000,
            "long_liq_usd": 18_000,
            "short_liq_usd": 142_000,
            "total_liq_usd": 160_000,
            "imbalance_ratio": 7.8,
            "price_change_5m_pct": 2.4,
            "reasoning": ["SHORT_LIQUIDATIONS_DOMINATE", "PRICE_CONFIRMED_UP"],
        },
        {
            "type": "liquidation_alert",
            "symbol": "SUIUSDT",
            "direction": "BEARISH",
            "price": 2.995,
            "timestamp": timestamp_ms - 95_000,
            "long_liq_usd": 121_000,
            "short_liq_usd": 19_000,
            "total_liq_usd": 140_000,
            "imbalance_ratio": 6.4,
            "price_change_5m_pct": -2.2,
            "reasoning": ["LONG_LIQUIDATIONS_DOMINATE", "PRICE_CONFIRMED_DOWN"],
        },
        {
            "symbol": "DOGEUSDT",
            "score": 78,
            "price": 0.1832,
            "timestamp": timestamp_ms - 55_000,
            "reasoning": ["VOLUME_SPIKE", "RELATIVE_STRENGTH", "ABSORPTION"],
            "intelligence": {
                "tier": "A",
                "signal_status": "RAW",
                "risk_level": "MEDIUM",
                "trap_probability": 0.28,
                "market_context": {"state": "risk-on"},
                "structure": {"breakout_status": "breaking_range_high"},
                "explanation": "Volume and relative strength improved while BTC stayed stable.",
            },
        },
    ]


def seed_redis_alerts(client: redis.Redis, timestamp_ms: int, reset: bool) -> None:
    if reset:
        client.delete("signal_analytics", "telegram_alerts")
    for alert in demo_alerts(timestamp_ms):
        client.xadd(
            "signal_analytics",
            {"data": json.dumps(alert, separators=(",", ":"))},
            maxlen=5000,
            approximate=True,
        )


def reset_sqlite_demo_rows(store: EventStore) -> None:
    placeholders = ",".join("?" for _ in DEMO_SYMBOLS)
    with store.connect() as conn:
        event_ids = [
            row["id"]
            for row in conn.execute(
                f"SELECT id FROM events WHERE symbol IN ({placeholders})",
                DEMO_SYMBOLS,
            ).fetchall()
        ]
        liq_event_ids = [
            row["id"]
            for row in conn.execute(
                f"SELECT id FROM liquidation_events WHERE symbol IN ({placeholders})",
                DEMO_SYMBOLS,
            ).fetchall()
        ]
        decision_ids = [
            row["id"]
            for row in conn.execute(
                f"SELECT id FROM liquidation_decisions WHERE symbol IN ({placeholders})",
                DEMO_SYMBOLS,
            ).fetchall()
        ]

        if event_ids:
            ids = ",".join("?" for _ in event_ids)
            conn.execute(
                f"DELETE FROM event_outcomes WHERE event_id IN ({ids})", event_ids
            )
            conn.execute(f"DELETE FROM events WHERE id IN ({ids})", event_ids)
        if decision_ids:
            ids = ",".join("?" for _ in decision_ids)
            conn.execute(
                f"DELETE FROM liquidation_decision_outcomes WHERE decision_id IN ({ids})",
                decision_ids,
            )
            conn.execute(
                f"DELETE FROM liquidation_decisions WHERE id IN ({ids})", decision_ids
            )
        if liq_event_ids:
            ids = ",".join("?" for _ in liq_event_ids)
            conn.execute(
                f"DELETE FROM liquidation_event_outcomes WHERE event_id IN ({ids})",
                liq_event_ids,
            )
            conn.execute(
                f"DELETE FROM liquidation_events WHERE id IN ({ids})", liq_event_ids
            )


def seed_statistical_events(store: EventStore, timestamp_ms: int) -> None:
    events = [
        (
            "XRPUSDT",
            "UP_IMPULSE",
            0.6421,
            2.4,
            6.1,
            8.4,
            "high",
            "above",
            "rising",
            "breakout",
        ),
        (
            "SUIUSDT",
            "DOWN_IMPULSE",
            2.995,
            -2.2,
            -5.8,
            -7.1,
            "high",
            "below",
            "rising",
            "breakdown",
        ),
        (
            "PEPEUSDT",
            "UP_IMPULSE",
            0.000012,
            3.1,
            7.2,
            9.6,
            "extreme",
            "above",
            "flat",
            "breakout",
        ),
    ]
    for index, item in enumerate(events):
        (
            symbol,
            direction,
            price,
            move_5m,
            move_15m,
            move_30m,
            volume_bucket,
            vwap_bucket,
            oi_bucket,
            regime,
        ) = item
        event_ts = timestamp_ms - (index + 2) * 12 * 60_000
        event_id = store.insert_event(
            {
                "symbol": symbol,
                "timestamp_ms": event_ts,
                "direction": direction,
                "current_price": price,
                "price_change_5m": move_5m,
                "price_change_15m": move_15m,
                "price_change_30m": move_30m,
                "volume_ratio_60m": 2.4 + index * 0.35,
                "vwap_60m": price * 0.97,
                "vwap_120m": price * 0.955,
                "vwap_distance_60m_pct": abs(move_15m) * 0.55,
                "open_interest_change_15m": 5.0 + index,
                "volume_bucket": volume_bucket,
                "vwap_bucket": vwap_bucket,
                "oi_bucket": oi_bucket,
                "oi_price_regime": regime,
                "status": "COMPLETED",
            }
        )
        direction_sign = 1 if direction == "UP_IMPULSE" else -1
        store.upsert_outcome(
            event_id,
            {
                "symbol": symbol,
                "event_timestamp_ms": event_ts,
                "future_return_5m": direction_sign * (0.8 + index * 0.15),
                "future_return_15m": direction_sign * (1.9 + index * 0.2),
                "future_return_30m": direction_sign * (3.2 + index * 0.25),
                "future_return_60m": direction_sign * (4.1 + index * 0.3),
                "future_return_120m": direction_sign * (5.4 + index * 0.35),
                "max_favorable_5m": 1.2 + index * 0.1,
                "max_favorable_15m": 2.5 + index * 0.2,
                "max_favorable_30m": 4.1 + index * 0.2,
                "max_favorable_60m": 5.8 + index * 0.3,
                "max_favorable_120m": 7.0 + index * 0.3,
                "max_adverse_5m": -0.4,
                "max_adverse_15m": -0.8,
                "max_adverse_30m": -1.1,
                "max_adverse_60m": -1.6,
                "max_adverse_120m": -2.0,
                "pullback_or_bounce_5m": 0.4,
                "pullback_or_bounce_15m": 0.9,
                "pullback_or_bounce_30m": 1.2,
                "pullback_or_bounce_60m": 1.8,
                "pullback_or_bounce_120m": 2.1,
                "completed_at_ms": timestamp_ms,
            },
        )

    store.replace_stats(
        [
            {
                "direction": "UP_IMPULSE",
                "volume_bucket": "high",
                "vwap_bucket": "above",
                "oi_bucket": "rising",
                "oi_price_regime": "breakout",
                "sample_size": 74,
                "prob_pullback_or_bounce_1pct": 38,
                "prob_pullback_or_bounce_2pct": 24,
                "prob_pullback_or_bounce_3pct": 14,
                "prob_pullback_or_bounce_5pct": 6,
                "prob_continuation_1pct": 71,
                "prob_continuation_2pct": 62,
                "prob_continuation_3pct": 49,
                "prob_continuation_5pct": 31,
                "avg_return_30m": 2.7,
                "avg_return_60m": 3.6,
                "avg_return_120m": 4.4,
                "median_return_30m": 2.2,
                "median_return_60m": 3.1,
                "median_return_120m": 3.9,
                "avg_max_adverse_60m": -1.4,
                "avg_max_favorable_60m": 5.2,
                "bias": "CONTINUATION",
                "confidence": "HIGH",
                "updated_at_ms": timestamp_ms,
            },
            {
                "direction": "DOWN_IMPULSE",
                "volume_bucket": "high",
                "vwap_bucket": "below",
                "oi_bucket": "rising",
                "oi_price_regime": "breakdown",
                "sample_size": 58,
                "prob_pullback_or_bounce_1pct": 33,
                "prob_pullback_or_bounce_2pct": 21,
                "prob_pullback_or_bounce_3pct": 12,
                "prob_pullback_or_bounce_5pct": 4,
                "prob_continuation_1pct": 68,
                "prob_continuation_2pct": 57,
                "prob_continuation_3pct": 42,
                "prob_continuation_5pct": 25,
                "avg_return_30m": -2.4,
                "avg_return_60m": -3.3,
                "avg_return_120m": -4.0,
                "median_return_30m": -2.0,
                "median_return_60m": -2.8,
                "median_return_120m": -3.5,
                "avg_max_adverse_60m": -5.0,
                "avg_max_favorable_60m": 1.5,
                "bias": "CONTINUATION",
                "confidence": "MEDIUM",
                "updated_at_ms": timestamp_ms,
            },
        ]
    )


def seed_liquidation_ai(store: EventStore, timestamp_ms: int) -> None:
    events = [
        ("SOLUSDT", "SHORT_SQUEEZE", 155.2, 18_000, 142_000, "LONG", 68, 21),
        ("SUIUSDT", "LONG_FLUSH", 2.995, 121_000, 19_000, "SHORT", 63, 24),
        ("XRPUSDT", "SHORT_SQUEEZE", 0.6421, 22_000, 98_000, "WATCH", 54, 33),
    ]
    event_rows = []
    for index, (
        symbol,
        direction,
        price,
        long_liq,
        short_liq,
        signal,
        cont,
        mr,
    ) in enumerate(events):
        total_liq = long_liq + short_liq
        event_ts = timestamp_ms - (index + 1) * 8 * 60_000
        event_id = store.insert_liquidation_event(
            {
                "symbol": symbol,
                "timestamp_ms": event_ts,
                "direction": direction,
                "event_price": price,
                "price_change_5m": 2.4 if direction == "SHORT_SQUEEZE" else -2.2,
                "price_change_15m": 5.5 if direction == "SHORT_SQUEEZE" else -4.8,
                "volume_ratio_60m": 2.5,
                "long_liq_usd_5m": long_liq,
                "short_liq_usd_5m": short_liq,
                "total_liq_usd_5m": total_liq,
                "liq_imbalance_ratio": round(
                    max(long_liq, short_liq) / max(min(long_liq, short_liq), 1), 2
                ),
                "liq_event_count_5m": 34 + index * 7,
                "bid_depth": 1_800_000,
                "ask_depth": 1_650_000,
                "depth_imbalance": 0.08,
                "volume_depth_ratio": 0.42,
                "open_interest": 15_500_000,
                "open_interest_change_15m": 6.2,
                "market_cap": 21_000_000_000,
                "cmc_rank": 6 + index,
                "volume_24h": 2_600_000_000,
                "percent_change_24h": 8.4 if direction == "SHORT_SQUEEZE" else -6.1,
                "circulating_supply": 120_000_000,
                "market_cap_bucket": "large",
                "liq_size_bucket": "large",
                "liq_imbalance_bucket": "extreme",
                "price_move_bucket": "strong",
                "volume_bucket": "high",
                "oi_bucket": "rising",
                "exhaustion_score": 22 if signal != "WATCH" else 54,
                "exhaustion_state": "LOW" if signal != "WATCH" else "MEDIUM",
                "exhaustion_reasons": json.dumps(["fresh_impulse", "depth_available"]),
                "relative_strength_value": (
                    1.35 if direction == "SHORT_SQUEEZE" else -1.18
                ),
                "relative_strength_state": (
                    "STRONG" if direction == "SHORT_SQUEEZE" else "WEAK"
                ),
                "status": "COMPLETED",
            }
        )
        event = {
            "id": event_id,
            "symbol": symbol,
            "timestamp_ms": event_ts,
            "event_price": price,
            "direction": direction,
        }
        event_rows.append((event, signal, cont, mr))
        signed = 1 if signal == "LONG" else -1 if signal == "SHORT" else 0
        store.upsert_liquidation_outcome(
            event_id,
            {
                "symbol": symbol,
                "event_timestamp_ms": event_ts,
                "price_after_5m": price * (1 + signed * 0.006),
                "price_after_15m": price * (1 + signed * 0.014),
                "price_after_30m": price * (1 + signed * 0.023),
                "price_after_60m": price * (1 + signed * 0.037),
                "price_after_120m": price * (1 + signed * 0.049),
                "future_return_5m": signed * 0.6,
                "future_return_15m": signed * 1.4,
                "future_return_30m": signed * 2.3,
                "future_return_60m": signed * 3.7,
                "future_return_120m": signed * 4.9,
                "max_favorable_5m": 0.9,
                "max_favorable_15m": 1.9,
                "max_favorable_30m": 3.1,
                "max_favorable_60m": 5.0,
                "max_favorable_120m": 6.2,
                "max_adverse_5m": -0.4,
                "max_adverse_15m": -0.9,
                "max_adverse_30m": -1.2,
                "max_adverse_60m": -1.8,
                "max_adverse_120m": -2.1,
                "mean_reversion_5m": 0.2,
                "mean_reversion_15m": 0.5,
                "mean_reversion_30m": 0.7,
                "mean_reversion_60m": 1.0,
                "mean_reversion_120m": 1.4,
                "completed_at_ms": timestamp_ms,
            },
        )

    store.replace_liquidation_stats(
        [
            {
                "direction": "SHORT_SQUEEZE",
                "liq_size_bucket": "large",
                "liq_imbalance_bucket": "extreme",
                "price_move_bucket": "strong",
                "volume_bucket": "high",
                "oi_bucket": "rising",
                "market_cap_bucket": "large",
                "stats_mode": "strict",
                "sample_size": 83,
                "continuation_count": 56,
                "mean_reversion_count": 18,
                "continuation_probability": 68,
                "mean_reversion_probability": 21,
                "prob_mean_reversion_1pct": 25,
                "prob_mean_reversion_2pct": 16,
                "prob_mean_reversion_3pct": 9,
                "prob_continuation_1pct": 74,
                "prob_continuation_2pct": 63,
                "prob_continuation_3pct": 48,
                "avg_return_15m": 1.4,
                "avg_return_60m": 3.2,
                "median_return_15m": 1.1,
                "median_return_60m": 2.7,
                "avg_max_adverse_60m": -1.5,
                "avg_max_favorable_60m": 4.9,
                "bias": "CONTINUATION",
                "confidence": "HIGH",
                "updated_at_ms": timestamp_ms,
            },
            {
                "direction": "LONG_FLUSH",
                "liq_size_bucket": "large",
                "liq_imbalance_bucket": "extreme",
                "price_move_bucket": "strong",
                "volume_bucket": "high",
                "oi_bucket": "rising",
                "market_cap_bucket": "large",
                "stats_mode": "strict",
                "sample_size": 71,
                "continuation_count": 45,
                "mean_reversion_count": 17,
                "continuation_probability": 63,
                "mean_reversion_probability": 24,
                "prob_mean_reversion_1pct": 29,
                "prob_mean_reversion_2pct": 18,
                "prob_mean_reversion_3pct": 11,
                "prob_continuation_1pct": 69,
                "prob_continuation_2pct": 57,
                "prob_continuation_3pct": 43,
                "avg_return_15m": -1.2,
                "avg_return_60m": -2.9,
                "median_return_15m": -1.0,
                "median_return_60m": -2.4,
                "avg_max_adverse_60m": -4.4,
                "avg_max_favorable_60m": 1.4,
                "bias": "CONTINUATION",
                "confidence": "HIGH",
                "updated_at_ms": timestamp_ms,
            },
        ]
    )

    for event, signal, cont, mr in event_rows:
        decision_id = store.insert_liquidation_decision(
            event,
            {
                "signal": signal,
                "mode": "CONTINUATION" if signal != "WATCH" else "NO_EDGE",
                "confidence": "HIGH" if signal != "WATCH" else "LOW",
                "edge_score": 82 if signal != "WATCH" else 38,
                "entry_price": event["event_price"],
                "expected_window": "60m",
                "sample_size": 83 if event["direction"] == "SHORT_SQUEEZE" else 71,
                "stats_mode": "strict",
                "continuation_probability": cont,
                "mean_reversion_probability": mr,
                "median_return_60m": 2.7 if signal != "SHORT" else -2.4,
                "avg_max_adverse_60m": -1.5,
                "avg_max_favorable_60m": 4.9,
                "edge_ratio": 3.2,
                "expected_reward_risk": 2.8,
                "reason": "Demo decision from liquidation pressure and historical continuation edge.",
                "risk_notes": ["Demo data", "Confirm chart structure before execution"],
            },
        )
        for window, ret in ((5, 0.6), (15, 1.4), (30, 2.3), (60, 3.7), (120, 4.9)):
            signed = 1 if signal == "LONG" else -1 if signal == "SHORT" else 0
            store.upsert_liquidation_decision_outcome(
                decision_id,
                {
                    "event_id": event["id"],
                    "symbol": event["symbol"],
                    "signal": signal,
                    "window_minutes": window,
                    "entry_price": event["event_price"],
                    "end_price": event["event_price"] * (1 + signed * ret / 100),
                    "price_return_pct": signed * ret,
                    "return_pct": ret if signal in {"LONG", "SHORT"} else 0,
                    "mfe_pct": ret + 1.0,
                    "mae_pct": -0.8,
                    "outcome_type": "WIN" if signal in {"LONG", "SHORT"} else "FLAT",
                    "completed_at_ms": timestamp_ms,
                    "created_at_ms": timestamp_ms,
                },
            )
    store.rebuild_liquidation_decision_stats()


def seed_demo(reset: bool) -> None:
    Path(EVENT_DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    timestamp_ms = now_ms()
    redis_conn = redis_client()
    redis_conn.ping()
    store = EventStore(EVENT_DB_PATH)
    if reset:
        reset_sqlite_demo_rows(store)
    seed_redis_history(redis_conn, timestamp_ms)
    seed_redis_alerts(redis_conn, timestamp_ms, reset=reset)
    seed_statistical_events(store, timestamp_ms)
    seed_liquidation_ai(store, timestamp_ms)
    print(
        "Seeded demo data: "
        "5 realtime symbols, 5 alerts, 3 statistical events, 3 liquidation AI events."
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Seed dashboard data for hackathon demo mode."
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Clear demo streams and seeded rows for demo symbols before inserting data.",
    )
    args = parser.parse_args()
    seed_demo(reset=args.reset)


if __name__ == "__main__":
    main()
