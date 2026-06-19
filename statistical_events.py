import json
import statistics
import time
from typing import Any, Dict, List, Optional

from config import (
    STAT_EVENT_COOLDOWN_MINUTES,
    STAT_EVENT_MOVE_THRESHOLD_PCT,
    STAT_EVENT_VOLUME_RATIO_MIN,
    logger,
)
from event_store import EventStore

OUTCOME_WINDOWS = (5, 15, 30, 60, 120)
MAX_HISTORY_STALENESS_MS = 120_000


def pct_change(start: float, end: float) -> float:
    if not start:
        return 0.0
    return ((end - start) / start) * 100


def safe_float(value: Any, default: Any = 0.0) -> Any:
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def safe_int(value: Any, default: int | None = 0) -> int | None:
    try:
        if value is None:
            return default
        return int(value)
    except (TypeError, ValueError):
        return default


def serialize_quality(quality: Dict[str, Any]) -> str:
    return json.dumps(quality or {}, ensure_ascii=True, sort_keys=True)


def event_quality_fields(quality: Dict[str, Any]) -> Dict[str, Any]:
    is_usable = quality.get("is_usable")
    return {
        "data_quality_is_usable": (
            int(bool(is_usable)) if is_usable is not None else None
        ),
        "data_quality_skip_reasons": ",".join(quality.get("skip_reasons") or []),
        "data_quality_snapshot": serialize_quality(quality),
        "data_quality_history_points": safe_int(
            quality.get("history_points"), None
        ),
        "data_quality_history_gap_count": safe_int(
            quality.get("history_gap_count"), None
        ),
        "data_quality_last_update_age_ms": safe_float(
            quality.get("last_update_age_ms"), None
        ),
        "data_quality_history_latest_age_ms": safe_float(
            quality.get("history_latest_age_ms"), None
        ),
    }


def outcome_quality_fields(quality: Dict[str, Any]) -> Dict[str, Any]:
    fields = event_quality_fields(quality)
    return {
        f"outcome_{key}": value
        for key, value in fields.items()
    }


def last_n(values: List[float], n: int) -> List[float]:
    return values[-n:] if len(values) >= n else []


def timestamps_are_fresh(
    timestamps: List[float], now_ms: Optional[float] = None
) -> bool:
    if not timestamps:
        return False
    latest = safe_float(timestamps[-1])
    now = now_ms or time.time() * 1000
    return latest > 0 and now - latest <= MAX_HISTORY_STALENESS_MS


def timed_prices_after_event(
    prices: List[float], timestamps: List[float], event_timestamp_ms: float
) -> List[tuple]:
    pairs = []
    for timestamp, price in zip(timestamps, prices):
        timestamp_value = safe_float(timestamp)
        price_value = safe_float(price)
        if timestamp_value >= event_timestamp_ms and price_value > 0:
            pairs.append((timestamp_value, price_value))
    return pairs


def calculate_vwap(
    prices: List[float], volumes: List[float], window: int
) -> Optional[float]:
    price_window = last_n(prices, window)
    volume_window = last_n(volumes, window)
    if len(price_window) != window or len(volume_window) != window:
        return None
    total_volume = sum(volume_window)
    if total_volume <= 0:
        return None
    return (
        sum(price * volume for price, volume in zip(price_window, volume_window))
        / total_volume
    )


def calculate_atr_pct(
    highs: List[float], lows: List[float], closes: List[float], window: int = 15
) -> Optional[float]:
    if len(highs) < window or len(lows) < window or len(closes) < window + 1:
        return None

    true_ranges = []
    start = len(closes) - window
    for index in range(start, len(closes)):
        high = highs[index]
        low = lows[index]
        prev_close = closes[index - 1]
        true_ranges.append(
            max(high - low, abs(high - prev_close), abs(low - prev_close))
        )

    current_price = closes[-1]
    if not current_price:
        return None
    return (sum(true_ranges) / len(true_ranges) / current_price) * 100


def volume_bucket(volume_ratio: float) -> str:
    if volume_ratio >= 10:
        return "10x+"
    if volume_ratio >= 5:
        return "5-10x"
    if volume_ratio >= 3:
        return "3-5x"
    if volume_ratio >= 2:
        return "2-3x"
    if volume_ratio >= 1.5:
        return "1.5-2x"
    return "<1.5x"


def vwap_bucket(distance_pct: float) -> str:
    distance = abs(distance_pct)
    if distance >= 8:
        return "8%+"
    if distance >= 4:
        return "4-8%"
    if distance >= 2:
        return "2-4%"
    if distance >= 1:
        return "1-2%"
    return "0-1%"


def oi_bucket(change_pct: float) -> str:
    if change_pct >= 3:
        return "strong_rising"
    if change_pct >= 0.5:
        return "rising"
    if change_pct <= -0.5:
        return "falling"
    return "flat"


def oi_price_regime(direction: str, oi_change_pct: float) -> str:
    if abs(oi_change_pct) < 0.5:
        return "neutral"
    if direction == "UP_IMPULSE" and oi_change_pct > 0:
        return "long_build_up"
    if direction == "UP_IMPULSE" and oi_change_pct < 0:
        return "short_squeeze"
    if direction == "DOWN_IMPULSE" and oi_change_pct > 0:
        return "short_build_up"
    if direction == "DOWN_IMPULSE" and oi_change_pct < 0:
        return "long_squeeze"
    return "neutral"


class EventDetector:
    def __init__(self, store: EventStore):
        self.store = store

    def calculate_metrics(
        self, symbol: str, context: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        quality = context.get("quality") or {}
        if quality and not quality.get("is_usable", False):
            logger.debug(
                f"Skipped statistical event for {symbol} due to data quality: "
                f"{quality.get('skip_reasons', [])}"
            )
            return None

        prices = context.get("prices", [])
        volumes = context.get("volumes", [])
        highs = context.get("highs") or prices
        lows = context.get("lows") or prices
        closes = context.get("closes") or prices
        open_interests = context.get("open_interests", [])
        realtime = context.get("realtime", {})

        if len(prices) < 61 or len(volumes) < 61:
            return None
        if not timestamps_are_fresh(context.get("timestamps", [])):
            return None

        current_price = safe_float(realtime.get("last_price")) or prices[-1]
        if current_price <= 0:
            return None

        def change_for(window: int) -> float:
            if len(prices) <= window or not prices[-window - 1]:
                return 0.0
            return pct_change(prices[-window - 1], current_price)

        price_change_5m = change_for(5)
        price_change_15m = change_for(15)
        price_change_30m = change_for(30)

        recent_volume = sum(last_n(volumes, 5)) / 5
        baseline_volume = (
            sum(volumes[-65:-5]) / 60
            if len(volumes) >= 65
            else sum(volumes[:-5]) / max(len(volumes[:-5]), 1)
        )
        volume_ratio = recent_volume / baseline_volume if baseline_volume > 0 else 0.0

        vwap_60m = calculate_vwap(prices, volumes, 60)
        vwap_120m = calculate_vwap(prices, volumes, 120)
        vwap_distance_60m_pct = pct_change(vwap_60m, current_price) if vwap_60m else 0.0
        vwap_distance_120m_pct = (
            pct_change(vwap_120m, current_price) if vwap_120m else 0.0
        )
        atr_15m_pct = calculate_atr_pct(highs, lows, closes, 15) or 0.0

        impulse_basis = max(abs(price_change_15m), abs(price_change_30m))
        impulse_atr_15m = impulse_basis / atr_15m_pct if atr_15m_pct > 0 else 0.0

        current_oi = safe_float(realtime.get("open_interest"))
        if not current_oi and open_interests:
            current_oi = open_interests[-1]

        def oi_change(window: int) -> float:
            if len(open_interests) <= window and not current_oi:
                return 0.0
            source = (
                open_interests[-window - 1] if len(open_interests) > window else 0.0
            )
            return pct_change(source, current_oi) if source else 0.0

        direction = (
            "UP_IMPULSE"
            if (price_change_15m or price_change_30m) > 0
            else "DOWN_IMPULSE"
        )
        oi_change_15m = oi_change(15)

        return {
            "symbol": symbol,
            "timestamp_ms": safe_float(realtime.get("last_update"), time.time() * 1000),
            "direction": direction,
            "current_price": current_price,
            "price_change_5m": round(price_change_5m, 4),
            "price_change_15m": round(price_change_15m, 4),
            "price_change_30m": round(price_change_30m, 4),
            "volume_ratio_60m": round(volume_ratio, 4),
            "vwap_60m": round(vwap_60m, 10) if vwap_60m else None,
            "vwap_120m": round(vwap_120m, 10) if vwap_120m else None,
            "vwap_distance_60m_pct": round(vwap_distance_60m_pct, 4),
            "vwap_distance_120m_pct": round(vwap_distance_120m_pct, 4),
            "atr_15m_pct": round(atr_15m_pct, 4),
            "impulse_atr_15m": round(impulse_atr_15m, 4),
            "open_interest": round(current_oi, 6),
            "open_interest_change_5m": round(oi_change(5), 4),
            "open_interest_change_15m": round(oi_change_15m, 4),
            "open_interest_change_30m": round(oi_change(30), 4),
            "volume_bucket": volume_bucket(volume_ratio),
            "vwap_bucket": vwap_bucket(vwap_distance_60m_pct),
            "oi_bucket": oi_bucket(oi_change_15m),
            "oi_price_regime": oi_price_regime(direction, oi_change_15m),
            **event_quality_fields(quality),
        }

    def maybe_create_event(
        self, symbol: str, context: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        metrics = self.calculate_metrics(symbol, context)
        if not metrics:
            return None

        impulse_hit = (
            abs(metrics["price_change_15m"]) >= STAT_EVENT_MOVE_THRESHOLD_PCT
            or abs(metrics["price_change_30m"]) >= STAT_EVENT_MOVE_THRESHOLD_PCT
        )
        volume_hit = metrics["volume_ratio_60m"] >= STAT_EVENT_VOLUME_RATIO_MIN
        if not impulse_hit or not volume_hit:
            return None

        cooldown_since = (
            metrics["timestamp_ms"] - STAT_EVENT_COOLDOWN_MINUTES * 60 * 1000
        )
        if self.store.has_recent_event(
            symbol,
            metrics["direction"],
            cooldown_since,
            statuses=("PENDING", "COMPLETED"),
        ):
            return None

        event_id = self.store.insert_event(metrics)
        event = dict(metrics)
        event["id"] = event_id
        logger.info(
            f"Statistical event created {symbol} {event['direction']} "
            f"15m={event['price_change_15m']} 30m={event['price_change_30m']} "
            f"volume_ratio={event['volume_ratio_60m']}"
        )
        return event


class OutcomeTracker:
    def __init__(self, store: EventStore):
        self.store = store

    def calculate_outcome(
        self, event: Dict[str, Any], context: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        prices = context.get("prices", [])
        timestamps = context.get("timestamps", [])
        if len(prices) < 2 or len(timestamps) < 2:
            return None

        event_price = safe_float(event.get("current_price"))
        if event_price <= 0:
            return None

        post_event_prices = timed_prices_after_event(
            prices, timestamps, safe_float(event["timestamp_ms"])
        )
        if not post_event_prices:
            return None

        latest_timestamp = post_event_prices[-1][0]
        age_minutes = int((latest_timestamp - event["timestamp_ms"]) // 60000)
        if age_minutes <= 0:
            return None

        outcome = {
            "event_id": event["id"],
            "symbol": event["symbol"],
            "event_timestamp_ms": event["timestamp_ms"],
            **outcome_quality_fields(context.get("quality") or {}),
        }
        completed_windows = 0
        direction = event["direction"]

        for window in OUTCOME_WINDOWS:
            if age_minutes < window:
                continue
            window_end_ms = event["timestamp_ms"] + window * 60 * 1000
            window_prices = [
                price
                for timestamp, price in post_event_prices
                if timestamp <= window_end_ms
            ]
            if len(window_prices) < window:
                continue
            close_price = window_prices[window - 1]
            high = max(window_prices)
            low = min(window_prices)
            future_return = pct_change(event_price, close_price)

            if direction == "UP_IMPULSE":
                favorable = max(0.0, pct_change(event_price, high))
                adverse = min(0.0, pct_change(event_price, low))
                pullback_or_bounce = abs(adverse)
            else:
                favorable = max(0.0, pct_change(event_price, low) * -1)
                adverse = max(0.0, pct_change(event_price, high))
                pullback_or_bounce = adverse

            outcome[f"future_return_{window}m"] = round(future_return, 4)
            outcome[f"max_favorable_{window}m"] = round(favorable, 4)
            outcome[f"max_adverse_{window}m"] = round(adverse, 4)
            outcome[f"pullback_or_bounce_{window}m"] = round(pullback_or_bounce, 4)
            completed_windows += 1

        if completed_windows == 0:
            return None
        if completed_windows == len(OUTCOME_WINDOWS):
            outcome["completed_at_ms"] = time.time() * 1000
        return outcome

    def process_event(self, event: Dict[str, Any], context: Dict[str, Any]) -> bool:
        outcome = self.calculate_outcome(event, context)
        if not outcome:
            age_minutes = (time.time() * 1000 - event["timestamp_ms"]) / 60000
            if age_minutes > 150:
                self.store.update_event_status(event["id"], "EXPIRED")
            return False

        self.store.upsert_outcome(event["id"], outcome)
        if outcome.get("completed_at_ms"):
            self.store.update_event_status(event["id"], "COMPLETED")
            return True
        return False


class StatsEngine:
    def __init__(self, store: EventStore):
        self.store = store

    @staticmethod
    def confidence(sample_size: int) -> str:
        if sample_size >= 100:
            return "STRONG"
        if sample_size >= 50:
            return "HIGH"
        if sample_size >= 20:
            return "MEDIUM"
        return "LOW"

    @staticmethod
    def average(values: List[float]) -> float:
        values = [value for value in values if value is not None]
        return round(sum(values) / len(values), 4) if values else 0.0

    @staticmethod
    def median(values: List[float]) -> float:
        values = [value for value in values if value is not None]
        return round(statistics.median(values), 4) if values else 0.0

    @staticmethod
    def probability(values: List[float], threshold: float) -> float:
        values = [value for value in values if value is not None]
        if not values:
            return 0.0
        return round(
            (sum(1 for value in values if value >= threshold) / len(values)) * 100, 2
        )

    @staticmethod
    def bias(
        direction: str,
        sample_size: int,
        pullback_3: float,
        continuation_3: float,
        avg_return_60m: float,
    ) -> str:
        if sample_size < 20:
            return "LOW_SAMPLE"
        against_impulse = (
            avg_return_60m < 0 if direction == "UP_IMPULSE" else avg_return_60m > 0
        )
        with_impulse = (
            avg_return_60m > 0 if direction == "UP_IMPULSE" else avg_return_60m < 0
        )
        if pullback_3 >= 55 and against_impulse:
            return "MEAN_REVERSION"
        if continuation_3 >= 55 and with_impulse:
            return "CONTINUATION"
        return "NO_EDGE"

    def rebuild(self) -> int:
        import sqlite3

        with self.store.connect() as conn:
            rows = conn.execute("""
                SELECT e.*, o.*
                FROM events e
                JOIN event_outcomes o ON o.event_id = e.id
                WHERE e.status = 'COMPLETED'
                """).fetchall()

        groups: Dict[tuple, List[sqlite3.Row]] = {}
        for row in rows:
            key = (
                row["direction"],
                row["volume_bucket"],
                row["vwap_bucket"],
                row["oi_bucket"],
                row["oi_price_regime"],
            )
            groups.setdefault(key, []).append(row)

        stats = []
        now_ms = time.time() * 1000
        for key, group_rows in groups.items():
            direction, vol_bucket, vw_bucket, open_interest_bucket, regime = key
            sample_size = len(group_rows)
            pullbacks = [
                safe_float(row["pullback_or_bounce_60m"]) for row in group_rows
            ]
            continuations = [safe_float(row["max_favorable_60m"]) for row in group_rows]
            return_30 = [safe_float(row["future_return_30m"]) for row in group_rows]
            return_60 = [safe_float(row["future_return_60m"]) for row in group_rows]
            return_120 = [safe_float(row["future_return_120m"]) for row in group_rows]
            adverse_60 = [safe_float(row["max_adverse_60m"]) for row in group_rows]
            favorable_60 = [safe_float(row["max_favorable_60m"]) for row in group_rows]
            pullback_3 = self.probability(pullbacks, 3)
            continuation_3 = self.probability(continuations, 3)
            avg_60 = self.average(return_60)

            stats.append(
                {
                    "direction": direction,
                    "volume_bucket": vol_bucket,
                    "vwap_bucket": vw_bucket,
                    "oi_bucket": open_interest_bucket,
                    "oi_price_regime": regime,
                    "sample_size": sample_size,
                    "prob_pullback_or_bounce_1pct": self.probability(pullbacks, 1),
                    "prob_pullback_or_bounce_2pct": self.probability(pullbacks, 2),
                    "prob_pullback_or_bounce_3pct": pullback_3,
                    "prob_pullback_or_bounce_5pct": self.probability(pullbacks, 5),
                    "prob_continuation_1pct": self.probability(continuations, 1),
                    "prob_continuation_2pct": self.probability(continuations, 2),
                    "prob_continuation_3pct": continuation_3,
                    "prob_continuation_5pct": self.probability(continuations, 5),
                    "avg_return_30m": self.average(return_30),
                    "avg_return_60m": avg_60,
                    "avg_return_120m": self.average(return_120),
                    "median_return_30m": self.median(return_30),
                    "median_return_60m": self.median(return_60),
                    "median_return_120m": self.median(return_120),
                    "avg_max_adverse_60m": self.average(adverse_60),
                    "avg_max_favorable_60m": self.average(favorable_60),
                    "bias": self.bias(
                        direction, sample_size, pullback_3, continuation_3, avg_60
                    ),
                    "confidence": self.confidence(sample_size),
                    "updated_at_ms": now_ms,
                }
            )

        self.store.replace_stats(stats)
        return len(stats)
