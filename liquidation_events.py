import statistics
import json
import time
from typing import Any, Dict, List, Optional

from config import (
    LIQUIDATION_BURST_COOLDOWN_SECONDS,
    LIQUIDATION_BURST_IDLE_TIMEOUT_SECONDS,
    LIQUIDATION_BURST_MAX_LIFETIME_SECONDS,
    LIQUIDATION_BURST_MIN_TOTAL_USD,
    LIQUIDATION_EVENT_COOLDOWN_MINUTES,
    LIQUIDATION_IMBALANCE_RATIO,
    LIQUIDATION_MIN_PRICE_CHANGE_PCT,
    LIQUIDATION_MIN_TOTAL_USD,
    logger,
)
from event_store import EventStore
from liquidation_alerts import price_change_for_window
from market_context import market_cap_bucket
from statistical_events import (
    OUTCOME_WINDOWS,
    pct_change,
    safe_float,
    timed_prices_after_event,
)


def _bucket_volume_ratio(value: float) -> str:
    if value >= 10:
        return "10x+"
    if value >= 5:
        return "5-10x"
    if value >= 3:
        return "3-5x"
    if value >= 1.5:
        return "1.5-3x"
    return "<1.5x"


def _bucket_liq_size(total_usd: float) -> str:
    if total_usd >= 5_000_000:
        return "5m+"
    if total_usd >= 1_000_000:
        return "1m-5m"
    if total_usd >= 500_000:
        return "500k-1m"
    if total_usd >= 100_000:
        return "100k-500k"
    if total_usd >= 0:
        return "0-100k"
    return "unknown"


def _bucket_imbalance(ratio: float) -> str:
    if ratio >= 10:
        return "10x+"
    if ratio >= 5:
        return "5-10x"
    if ratio >= 3:
        return "3-5x"
    return "<3x"


def _bucket_price_move(change_pct: float) -> str:
    move = abs(change_pct)
    if move >= 8:
        return "8%+"
    if move >= 4:
        return "4-8%"
    if move >= 2:
        return "2-4%"
    if move >= 1:
        return "1-2%"
    return "<1%"


def _bucket_oi(change_pct: float) -> str:
    if change_pct >= 3:
        return "strong_rising"
    if change_pct >= 0.5:
        return "rising"
    if change_pct <= -0.5:
        return "falling"
    return "flat"


def _imbalance_ratio(numerator: float, denominator: float) -> float:
    if numerator <= 0:
        return 0.0
    if denominator <= 0:
        return numerator
    return numerator / denominator


def _change_for(prices: List[float], current_price: float, window: int) -> float:
    if len(prices) <= window or current_price <= 0 or prices[-window - 1] <= 0:
        return 0.0
    return pct_change(prices[-window - 1], current_price)


def _volume_ratio(volumes: List[float]) -> float:
    if len(volumes) < 65:
        return 0.0
    recent = sum(volumes[-5:]) / 5
    baseline = sum(volumes[-65:-5]) / 60
    return recent / baseline if baseline > 0 else 0.0


def _oi_change(open_interests: List[float], current_oi: float, window: int) -> float:
    if len(open_interests) <= window or current_oi <= 0:
        return 0.0
    return pct_change(open_interests[-window - 1], current_oi)


def _relative_strength_state(value: float) -> str:
    if value > 0.015:
        return "LEADER"
    if value > 0:
        return "POSITIVE"
    if value < -0.015:
        return "LAGGARD"
    return "NEUTRAL"


def _relative_strength(
    prices: List[float], btc_context: Optional[Dict[str, Any]]
) -> Dict[str, Any]:
    btc_prices = [safe_float(value) for value in (btc_context or {}).get("prices", [])]
    if len(prices) < 30 or len(btc_prices) < 30:
        return {"value": 0.0, "state": "UNKNOWN"}
    asset_window = prices[-30:]
    btc_window = btc_prices[-30:]
    asset_change = pct_change(asset_window[0], asset_window[-1]) / 100
    btc_change = pct_change(btc_window[0], btc_window[-1]) / 100
    value = asset_change - btc_change
    return {"value": round(value, 5), "state": _relative_strength_state(value)}


def _exhaustion_features(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    score = 0
    reasons = []
    total_liq = safe_float(snapshot.get("total_liq_usd_5m"))
    imbalance = safe_float(snapshot.get("liq_imbalance_ratio"))
    volume_ratio = safe_float(snapshot.get("volume_ratio_60m"))
    price_move = abs(safe_float(snapshot.get("price_change_15m")))
    oi_change = safe_float(snapshot.get("open_interest_change_15m"))
    volume_depth = safe_float(snapshot.get("volume_depth_ratio"))

    if total_liq >= 5_000_000:
        score += 25
        reasons.append("liquidation_size_5m_plus")
    elif total_liq >= 1_000_000:
        score += 18
        reasons.append("liquidation_size_1m_plus")
    elif total_liq >= 500_000:
        score += 10
        reasons.append("liquidation_size_500k_plus")

    if imbalance >= 10:
        score += 20
        reasons.append("liquidation_imbalance_10x_plus")
    elif imbalance >= 5:
        score += 14
        reasons.append("liquidation_imbalance_5x_plus")
    elif imbalance >= 3:
        score += 8
        reasons.append("liquidation_imbalance_3x_plus")

    if volume_ratio >= 10:
        score += 18
        reasons.append("volume_ratio_10x_plus")
    elif volume_ratio >= 5:
        score += 12
        reasons.append("volume_ratio_5x_plus")
    elif volume_ratio >= 3:
        score += 8
        reasons.append("volume_ratio_3x_plus")

    if price_move >= 8:
        score += 16
        reasons.append("price_move_8pct_plus")
    elif price_move >= 4:
        score += 12
        reasons.append("price_move_4pct_plus")
    elif price_move >= 2:
        score += 6
        reasons.append("price_move_2pct_plus")

    if oi_change <= -0.5:
        score += 12
        reasons.append("open_interest_falling")
    elif oi_change >= 3:
        score -= 8
        reasons.append("open_interest_strong_rising")

    if volume_depth >= 1:
        score += 8
        reasons.append("volume_large_vs_depth")

    score = max(0, min(100, score))
    if score >= 70:
        state = "HIGH"
    elif score >= 40:
        state = "MEDIUM"
    else:
        state = "LOW"

    return {
        "exhaustion_score": score,
        "exhaustion_state": state,
        "exhaustion_reasons": json.dumps(reasons, separators=(",", ":")),
    }


class LiquidationBurstAggregator:
    def __init__(
        self,
        idle_timeout_seconds: int = LIQUIDATION_BURST_IDLE_TIMEOUT_SECONDS,
        max_lifetime_seconds: int = LIQUIDATION_BURST_MAX_LIFETIME_SECONDS,
        cooldown_seconds: int = LIQUIDATION_BURST_COOLDOWN_SECONDS,
        min_total_usd: float = LIQUIDATION_BURST_MIN_TOTAL_USD,
    ):
        self.idle_timeout_ms = idle_timeout_seconds * 1000
        self.max_lifetime_ms = max_lifetime_seconds * 1000
        self.cooldown_ms = cooldown_seconds * 1000
        self.min_total_usd = min_total_usd
        self.active: Dict[tuple, Dict[str, Any]] = {}
        self.last_closed: Dict[tuple, Dict[str, Any]] = {}

    @staticmethod
    def _key(raw_print: Dict[str, Any]) -> tuple:
        return raw_print.get("symbol"), raw_print.get("direction")

    def add_print(self, raw_print: Dict[str, Any]) -> List[Dict[str, Any]]:
        closed = self.flush_expired(safe_float(raw_print.get("ts_ms")))
        key = self._key(raw_print)
        if not key[0] or not key[1]:
            return closed

        active = self.active.get(key)
        if active is None:
            self.active[key] = self._new_burst(raw_print)
            return closed

        ts_ms = safe_float(raw_print.get("ts_ms"))
        gap_ms = ts_ms - safe_float(active.get("last_print_ts_ms"))
        age_ms = ts_ms - safe_float(active.get("burst_start_ts_ms"))
        if gap_ms > self.idle_timeout_ms or age_ms > self.max_lifetime_ms:
            closed.extend(self._close_key(key, close_time_ms=ts_ms))
            self.active[key] = self._new_burst(raw_print)
            return closed

        self._append_print(active, raw_print)
        return closed

    def flush_expired(self, now_ms: Optional[float] = None) -> List[Dict[str, Any]]:
        now_ms = safe_float(now_ms, time.time() * 1000)
        closed: List[Dict[str, Any]] = []
        for key, active in list(self.active.items()):
            idle_ms = now_ms - safe_float(active.get("last_print_ts_ms"))
            age_ms = now_ms - safe_float(active.get("burst_start_ts_ms"))
            if idle_ms > self.idle_timeout_ms or age_ms >= self.max_lifetime_ms:
                closed.extend(self._close_key(key, close_time_ms=now_ms))
        return closed

    def close_all(self) -> List[Dict[str, Any]]:
        closed: List[Dict[str, Any]] = []
        for key in list(self.active.keys()):
            closed.extend(self._close_key(key))
        return closed

    def mark_persisted(self, burst: Dict[str, Any], burst_id: int) -> None:
        key = burst.get("symbol"), burst.get("direction")
        previous = self.last_closed.get(key)
        if not previous:
            return
        if previous.get("burst_start_ts_ms") == burst.get(
            "burst_start_ts_ms"
        ) and previous.get("burst_end_ts_ms") == burst.get("burst_end_ts_ms"):
            previous["id"] = burst_id

    def _new_burst(self, raw_print: Dict[str, Any]) -> Dict[str, Any]:
        ts_ms = safe_float(raw_print.get("ts_ms"), time.time() * 1000)
        price = safe_float(raw_print.get("price"))
        burst = {
            "symbol": raw_print.get("symbol"),
            "direction": raw_print.get("direction"),
            "position_side": raw_print.get("position_side"),
            "burst_start_ts_ms": ts_ms,
            "burst_end_ts_ms": ts_ms,
            "last_print_ts_ms": ts_ms,
            "duration_ms": 0.0,
            "event_count": 0,
            "total_liq_usd": 0.0,
            "max_single_liq_usd": 0.0,
            "weighted_price_sum": 0.0,
            "price_at_start": price,
            "price_at_end": price,
            "event_price": price,
            "source": raw_print.get("source", "live"),
        }
        self._append_print(burst, raw_print)
        return burst

    @staticmethod
    def _append_print(burst: Dict[str, Any], raw_print: Dict[str, Any]) -> None:
        ts_ms = safe_float(raw_print.get("ts_ms"), burst["last_print_ts_ms"])
        price = safe_float(raw_print.get("price"))
        usd_notional = safe_float(raw_print.get("usd_notional"))
        burst["burst_end_ts_ms"] = ts_ms
        burst["last_print_ts_ms"] = ts_ms
        burst["duration_ms"] = ts_ms - safe_float(burst.get("burst_start_ts_ms"))
        burst["event_count"] += 1
        burst["total_liq_usd"] += usd_notional
        burst["max_single_liq_usd"] = max(
            safe_float(burst.get("max_single_liq_usd")), usd_notional
        )
        burst["weighted_price_sum"] += price * usd_notional
        if price > 0:
            burst["price_at_end"] = price
            burst["event_price"] = price

    def _close_key(
        self, key: tuple, close_time_ms: Optional[float] = None
    ) -> List[Dict[str, Any]]:
        active = self.active.pop(key, None)
        if not active:
            return []

        total_liq = safe_float(active.get("total_liq_usd"))
        if total_liq < self.min_total_usd:
            return []

        start_price = safe_float(active.get("price_at_start"))
        end_price = safe_float(active.get("price_at_end"))
        previous = self.last_closed.get(key)
        is_correlated_child = 0
        parent_burst_id = None
        if previous:
            previous_end = safe_float(
                previous.get("_correlation_end_ts_ms"), previous.get("burst_end_ts_ms")
            )
            gap_ms = safe_float(active.get("burst_start_ts_ms")) - previous_end
            if 0 <= gap_ms <= self.cooldown_ms:
                is_correlated_child = 1
                parent_burst_id = previous.get("id")

        burst = {
            "symbol": active.get("symbol"),
            "direction": active.get("direction"),
            "position_side": active.get("position_side"),
            "burst_start_ts_ms": active.get("burst_start_ts_ms"),
            "burst_end_ts_ms": active.get("burst_end_ts_ms"),
            "duration_ms": active.get("duration_ms"),
            "event_count": active.get("event_count"),
            "total_liq_usd": round(total_liq, 8),
            "max_single_liq_usd": round(
                safe_float(active.get("max_single_liq_usd")), 8
            ),
            "vwap_liq_price": (
                round(safe_float(active.get("weighted_price_sum")) / total_liq, 10)
                if total_liq > 0
                else 0.0
            ),
            "price_at_start": start_price,
            "price_at_end": end_price,
            "price_change_during_burst_pct": round(
                pct_change(start_price, end_price), 6
            ),
            "event_price": active.get("event_price"),
            "source": active.get("source", "live"),
            "is_correlated_child": is_correlated_child,
            "parent_burst_id": parent_burst_id,
        }
        previous_for_correlation = dict(burst)
        previous_for_correlation["_correlation_end_ts_ms"] = max(
            safe_float(burst.get("burst_end_ts_ms")), safe_float(close_time_ms)
        )
        self.last_closed[key] = previous_for_correlation
        return [burst]


class LiquidationEventDetector:
    def __init__(self, store: EventStore):
        self.store = store

    def calculate_snapshot(
        self,
        symbol: str,
        market_context: Dict[str, Any],
        liquidation_context: Dict[str, Any],
        cmc_context: Optional[Dict[str, Any]] = None,
        btc_context: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        quality = market_context.get("quality") or {}
        if quality and not quality.get("is_usable", False):
            return None

        realtime = market_context.get("realtime") or {}
        prices = [safe_float(value) for value in market_context.get("prices", [])]
        volumes = [safe_float(value) for value in market_context.get("volumes", [])]
        open_interests = [
            safe_float(value) for value in market_context.get("open_interests", [])
        ]
        current_price = safe_float(realtime.get("last_price")) or (
            prices[-1] if prices else 0.0
        )
        if current_price <= 0 or len(prices) < 16:
            return None

        long_liq = safe_float(liquidation_context.get("long_liq_usd"))
        short_liq = safe_float(liquidation_context.get("short_liq_usd"))
        total_liq = long_liq + short_liq
        if total_liq < LIQUIDATION_MIN_TOTAL_USD:
            return None

        price_change_5m = price_change_for_window(market_context, 5)
        if abs(price_change_5m) < LIQUIDATION_MIN_PRICE_CHANGE_PCT:
            return None

        direction = None
        ratio = 0.0
        if short_liq > long_liq * LIQUIDATION_IMBALANCE_RATIO and price_change_5m > 0:
            direction = "SHORT_SQUEEZE"
            ratio = _imbalance_ratio(short_liq, long_liq)
        elif long_liq > short_liq * LIQUIDATION_IMBALANCE_RATIO and price_change_5m < 0:
            direction = "LONG_FLUSH"
            ratio = _imbalance_ratio(long_liq, short_liq)
        if not direction:
            return None

        bid_depth = safe_float(realtime.get("bid_depth"))
        ask_depth = safe_float(realtime.get("ask_depth"))
        depth_total = bid_depth + ask_depth
        minute_volume = safe_float(realtime.get("minute_vol"))
        current_oi = safe_float(realtime.get("open_interest")) or (
            open_interests[-1] if open_interests else 0.0
        )
        oi_change_15m = _oi_change(open_interests, current_oi, 15)
        volume_ratio = _volume_ratio(volumes)
        timestamp_ms = safe_float(realtime.get("last_update"), time.time() * 1000)
        if timestamp_ms < 1_000_000_000_000:
            timestamp_ms = time.time() * 1000
        cmc_context = cmc_context or {}
        market_cap = safe_float(cmc_context.get("market_cap"))

        rs = _relative_strength(prices, btc_context)
        snapshot = {
            "symbol": symbol,
            "timestamp_ms": timestamp_ms,
            "direction": direction,
            "event_price": current_price,
            "price_change_5m": round(price_change_5m, 4),
            "price_change_15m": round(_change_for(prices, current_price, 15), 4),
            "volume_ratio_60m": round(volume_ratio, 4),
            "long_liq_usd_5m": round(long_liq, 2),
            "short_liq_usd_5m": round(short_liq, 2),
            "total_liq_usd_5m": round(total_liq, 2),
            "liq_imbalance_ratio": round(ratio, 4),
            "liq_event_count_5m": int(liquidation_context.get("event_count") or 0),
            "bid_depth": round(bid_depth, 4),
            "ask_depth": round(ask_depth, 4),
            "depth_imbalance": round(_imbalance_ratio(bid_depth, ask_depth), 4),
            "volume_depth_ratio": (
                round(minute_volume / depth_total, 4) if depth_total > 0 else 0.0
            ),
            "open_interest": round(current_oi, 6),
            "open_interest_change_15m": round(oi_change_15m, 4),
            "market_cap": round(market_cap, 2),
            "cmc_rank": int(cmc_context.get("cmc_rank") or 0) or None,
            "volume_24h": round(safe_float(cmc_context.get("volume_24h")), 2),
            "percent_change_24h": round(
                safe_float(cmc_context.get("percent_change_24h")), 4
            ),
            "circulating_supply": round(
                safe_float(cmc_context.get("circulating_supply")), 4
            ),
            "market_cap_bucket": cmc_context.get("market_cap_bucket")
            or market_cap_bucket(market_cap),
            "liq_size_bucket": _bucket_liq_size(total_liq),
            "liq_imbalance_bucket": _bucket_imbalance(ratio),
            "price_move_bucket": _bucket_price_move(price_change_5m),
            "volume_bucket": _bucket_volume_ratio(volume_ratio),
            "oi_bucket": _bucket_oi(oi_change_15m),
            "relative_strength_value": rs["value"],
            "relative_strength_state": rs["state"],
        }
        snapshot.update(_exhaustion_features(snapshot))
        return snapshot

    def _add_enriched_features(
        self, snapshot: Dict[str, Any], context: Dict[str, Any]
    ) -> Dict[str, Any]:
        prices = context.get("prices", [])
        highs = context.get("highs", []) or prices
        lows = context.get("lows", []) or prices
        closes = context.get("closes", []) or prices

        bid_depth = safe_float(snapshot.get("bid_depth", 0))
        ask_depth = safe_float(snapshot.get("ask_depth", 0))
        mid_price = (
            (bid_depth + ask_depth) / 2
            if (bid_depth + ask_depth) > 0
            else snapshot.get("event_price")
        )

        if bid_depth > 0 and ask_depth > 0 and mid_price:
            snapshot["spread_pct"] = round((ask_depth - bid_depth) / mid_price * 100, 4)
        else:
            snapshot["spread_pct"] = 0.0

        snapshot["depth_imbalance"] = snapshot.get("depth_imbalance", 0)

        if len(highs) >= 15 and len(lows) >= 15 and len(closes) >= 16:
            true_ranges = []
            for i in range(len(closes) - 15, len(closes)):
                tr = max(
                    highs[i] - lows[i],
                    abs(highs[i] - closes[i - 1]),
                    abs(lows[i] - closes[i - 1]),
                )
                true_ranges.append(tr)
            avg_atr = sum(true_ranges) / len(true_ranges) if true_ranges else 0
            snapshot["atr_15m_pct"] = (
                round(avg_atr / snapshot.get("event_price", 1) * 100, 4)
                if avg_atr
                else 0.0
            )
            snapshot["realized_volatility_15m"] = round(
                (highs[-1] - lows[-1]) / snapshot.get("event_price", 1) * 100, 4
            )
        else:
            snapshot["atr_15m_pct"] = 0.0
            snapshot["realized_volatility_15m"] = 0.0

        if len(prices) >= 61:
            recent_vol = sum(prices[-5:]) / 5
            baseline_vol = sum(prices[-61:-5]) / 56
            snapshot["volume_zscore_rolling"] = (
                round((recent_vol - (baseline_vol or 1)) / (baseline_vol or 1) * 100, 4)
                if baseline_vol
                else 0.0
            )
        else:
            snapshot["volume_zscore_rolling"] = 0.0

        return snapshot

    def maybe_create_event(
        self,
        symbol: str,
        market_context: Dict[str, Any],
        liquidation_context: Dict[str, Any],
        cmc_context: Optional[Dict[str, Any]] = None,
        btc_context: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        snapshot = self.calculate_snapshot(
            symbol, market_context, liquidation_context, cmc_context, btc_context
        )
        if not snapshot:
            return None

        cooldown_since = (
            snapshot["timestamp_ms"] - LIQUIDATION_EVENT_COOLDOWN_MINUTES * 60 * 1000
        )
        if self.store.has_recent_liquidation_event(
            symbol,
            snapshot["direction"],
            cooldown_since,
            statuses=("PENDING", "COMPLETED"),
        ):
            return None

        event_id = self.store.insert_liquidation_event(snapshot)
        event = dict(snapshot)
        event["id"] = event_id
        logger.info(
            f"Liquidation statistical event created {symbol} {event['direction']} "
            f"total_liq={event['total_liq_usd_5m']} ratio={event['liq_imbalance_ratio']}"
        )
        return event

    def maybe_create_burst(
        self,
        symbol: str,
        market_context: Dict[str, Any],
        liquidation_context: Dict[str, Any],
        cmc_context: Optional[Dict[str, Any]] = None,
        btc_context: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        snapshot = self.calculate_snapshot(
            symbol, market_context, liquidation_context, cmc_context, btc_context
        )
        if not snapshot:
            return None

        snapshot = self._add_enriched_features(snapshot, market_context)

        cooldown_since = (
            snapshot["timestamp_ms"] - LIQUIDATION_BURST_COOLDOWN_SECONDS * 1000
        )
        if self.store.has_recent_liquidation_burst(
            symbol,
            snapshot["direction"],
            cooldown_since,
        ):
            return None

        burst = {
            "symbol": symbol,
            "direction": snapshot["direction"],
            "position_side": (
                "Sell" if snapshot["direction"] == "SHORT_SQUEEZE" else "Buy"
            ),
            "burst_start_ts_ms": snapshot["timestamp_ms"],
            "burst_end_ts_ms": snapshot["timestamp_ms"],
            "duration_ms": 0,
            "event_count": 1,
            "total_liq_usd": safe_float(snapshot.get("total_liq_usd_5m")),
            "max_single_liq_usd": safe_float(snapshot.get("total_liq_usd_5m")),
            "vwap_liq_price": safe_float(snapshot.get("event_price")),
            "price_at_start": safe_float(snapshot.get("event_price")),
            "price_at_end": safe_float(snapshot.get("event_price")),
            "price_change_during_burst_pct": 0.0,
            "event_price": safe_float(snapshot.get("event_price")),
            "source": "realtime",
            "is_correlated_child": 0,
            "parent_burst_id": None,
            "status": "PENDING",
        }
        for k, v in snapshot.items():
            burst[f"snapshot_{k}"] = v

        burst_id = self.store.insert_liquidation_burst(burst)
        burst["id"] = burst_id
        logger.info(
            f"Liquidation burst created {symbol} {burst['direction']} "
            f"total_liq={burst['total_liq_usd']} burst_id={burst_id}"
        )
        return burst


class LiquidationBurstOutcomeTracker:
    def __init__(self, store: EventStore):
        self.store = store

    def calculate_outcome(
        self, burst: Dict[str, Any], context: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        prices = context.get("prices", [])
        highs = context.get("highs", []) or prices
        lows = context.get("lows", []) or prices
        timestamps = context.get("timestamps", [])
        if len(prices) < 2 or len(timestamps) < 2:
            return None

        entry_price = safe_float(burst.get("event_price"))
        if entry_price <= 0:
            return None

        post_event_prices = timed_prices_after_event(
            prices, timestamps, safe_float(burst["burst_start_ts_ms"])
        )
        post_event_highs = timed_prices_after_event(
            highs, timestamps, safe_float(burst["burst_start_ts_ms"])
        )
        post_event_lows = timed_prices_after_event(
            lows, timestamps, safe_float(burst["burst_start_ts_ms"])
        )
        if not post_event_prices:
            return None

        latest_timestamp = post_event_prices[-1][0]
        age_minutes = int((latest_timestamp - burst["burst_start_ts_ms"]) // 60000)
        if age_minutes <= 0:
            return None

        direction = burst.get("direction")
        outcome = {
            "burst_id": burst.get("id"),
            "symbol": burst.get("symbol"),
            "entry_price": entry_price,
        }
        completed_windows = 0

        for window in (5, 15, 30, 60, 120):
            if age_minutes < window:
                continue
            window_end_ms = burst["burst_start_ts_ms"] + window * 60 * 1000
            window_prices = [
                price for ts, price in post_event_prices if ts <= window_end_ms
            ]
            window_highs = (
                [h for ts, h in post_event_highs if ts <= window_end_ms]
                if post_event_highs
                else []
            )
            window_lows = (
                [low for ts, low in post_event_lows if ts <= window_end_ms]
                if post_event_lows
                else []
            )

            if len(window_prices) < window:
                continue

            close_price = window_prices[window - 1]
            high = (
                max(window_prices + window_highs)
                if window_highs
                else max(window_prices)
            )
            low = (
                min(window_prices + window_lows) if window_lows else min(window_prices)
            )
            return_pct = pct_change(entry_price, close_price)

            if direction == "SHORT_SQUEEZE":
                mfe = max(0.0, pct_change(entry_price, high))
                mae = min(0.0, pct_change(entry_price, low))
            else:
                mfe = max(0.0, pct_change(entry_price, low) * -1)
                mae = max(0.0, pct_change(entry_price, high))

            outcome["end_price"] = close_price
            outcome["return_pct"] = round(return_pct, 4)
            outcome["mfe_pct"] = round(mfe, 4)
            outcome["mae_pct"] = round(mae, 4)
            outcome["time_to_peak_ms"] = None
            outcome["time_to_trough_ms"] = None

            if abs(mae) > 1e-6:
                efficiency = abs(return_pct) / abs(mae)
            else:
                efficiency = abs(return_pct) if abs(return_pct) > 1e-6 else 0.0
            outcome["efficiency_ratio"] = round(efficiency, 4)

            outcome_type = "NEUTRAL"
            if direction == "SHORT_SQUEEZE":
                outcome_type = "CONTINUATION" if return_pct > 0 else "MEAN_REVERSION"
            else:
                outcome_type = "CONTINUATION" if return_pct < 0 else "MEAN_REVERSION"
            outcome["outcome_type"] = outcome_type
            outcome["window_minutes"] = window
            completed_windows += 1

        if completed_windows == 0:
            return None
        if completed_windows == 5:
            outcome["completed_at_ms"] = time.time() * 1000
        return outcome

    def process_burst_outcomes(
        self, burst: Dict[str, Any], context: Dict[str, Any]
    ) -> bool:
        bursts_inserted = 0
        for window in (5, 15, 30, 60, 120):
            outcome = self.calculate_outcome_for_window(burst, context, window)
            if outcome:
                self.store.upsert_liquidation_burst_outcome(burst.get("id"), outcome)
                bursts_inserted += 1
        if bursts_inserted == 0:
            age_minutes = (time.time() * 1000 - burst["burst_start_ts_ms"]) / 60000
            if age_minutes > 120:
                self.store.update_liquidation_burst_status(burst.get("id"), "EXPIRED")
            return False
        if bursts_inserted == 5:
            self.store.update_liquidation_burst_status(burst.get("id"), "COMPLETED")
            return True
        return False

    def calculate_outcome_for_window(
        self, burst: Dict[str, Any], context: Dict[str, Any], window: int
    ) -> Optional[Dict[str, Any]]:
        prices = context.get("prices", [])
        highs = context.get("highs", []) or prices
        lows = context.get("lows", []) or prices
        timestamps = context.get("timestamps", [])
        if len(prices) < 2 or len(timestamps) < 2:
            return None

        entry_price = safe_float(burst.get("event_price"))
        if entry_price <= 0:
            return None

        post_event_prices = timed_prices_after_event(
            prices, timestamps, safe_float(burst["burst_start_ts_ms"])
        )
        if not post_event_prices:
            return None

        latest_timestamp = post_event_prices[-1][0]
        age_minutes = int((latest_timestamp - burst["burst_start_ts_ms"]) // 60000)
        if age_minutes < window:
            return None

        window_end_ms = burst["burst_start_ts_ms"] + window * 60 * 1000
        window_prices = [
            price for ts, price in post_event_prices if ts <= window_end_ms
        ]
        window_highs = (
            [
                h
                for ts, h in timed_prices_after_event(
                    highs, timestamps, burst["burst_start_ts_ms"]
                )
                if ts <= window_end_ms
            ]
            if highs
            else []
        )
        window_lows = (
            [
                low
                for ts, low in timed_prices_after_event(
                    lows, timestamps, burst["burst_start_ts_ms"]
                )
                if ts <= window_end_ms
            ]
            if lows
            else []
        )

        if len(window_prices) < window:
            return None

        close_price = window_prices[window - 1]
        high = max(window_prices + window_highs) if window_highs else max(window_prices)
        low = min(window_prices + window_lows) if window_lows else min(window_prices)
        return_pct = pct_change(entry_price, close_price)

        direction = burst.get("direction")
        if direction == "SHORT_SQUEEZE":
            mfe = max(0.0, pct_change(entry_price, high))
            mae = min(0.0, pct_change(entry_price, low))
        else:
            mfe = max(0.0, pct_change(entry_price, low) * -1)
            mae = max(0.0, pct_change(entry_price, high))

        outcome = {
            "burst_id": burst.get("id"),
            "symbol": burst.get("symbol"),
            "entry_price": entry_price,
            "end_price": close_price,
            "return_pct": round(return_pct, 4),
            "mfe_pct": round(mfe, 4),
            "mae_pct": round(mae, 4),
            "time_to_peak_ms": None,
            "time_to_trough_ms": None,
            "efficiency_ratio": (
                round(abs(return_pct) / abs(mae), 4) if abs(mae) > 1e-6 else 0.0
            ),
            "outcome_type": (
                "CONTINUATION"
                if (return_pct > 0 and direction == "SHORT_SQUEEZE")
                or (return_pct < 0 and direction == "LONG_FLUSH")
                else "MEAN_REVERSION"
            ),
            "window_minutes": window,
        }
        return outcome


class LiquidationBurstStatsEngine:
    def __init__(self, store: EventStore):
        self.store = store

    @staticmethod
    def row_get(row: Any, key: str, default: Any = None) -> Any:
        if hasattr(row, "get"):
            return row.get(key, default)
        if hasattr(row, "keys") and key in row.keys():
            return row[key]
        return default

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
    def _edge_ratio(avg_return: float, avg_mae: float) -> float:
        if abs(avg_mae) < 1e-6:
            return abs(avg_return) if abs(avg_return) > 1e-6 else 0.0
        return round(abs(avg_return) / abs(avg_mae), 4)

    @staticmethod
    def _profit_factor(positive_sum: float, negative_sum: float) -> float:
        negative_abs = abs(negative_sum)
        if negative_abs < 1e-6:
            return positive_sum if positive_sum > 0 else 0.0
        return round(positive_sum / negative_abs, 4)

    def rebuild(self) -> int:
        import sqlite3

        with self.store.connect() as conn:
            rows = conn.execute("""
                SELECT b.*, o.*
                FROM liquidation_bursts b
                JOIN liquidation_burst_outcomes o ON o.burst_id = b.id
                WHERE b.status = 'COMPLETED' AND b.is_correlated_child = 0
                """).fetchall()

        groups: Dict[tuple, List[sqlite3.Row]] = {}
        for row in rows:
            key = (
                row["direction"],
                self.row_get(row, "volume_bucket") or "unknown",
                self.row_get(row, "market_regime") or "unknown",
            )
            groups.setdefault(key, []).append(row)

        stats = []
        now_ms = time.time() * 1000
        for key, group_rows in groups.items():
            direction, vol_bucket, regime = key
            sample_size = len(group_rows)

            returns = [safe_float(row["return_pct"]) for row in group_rows]
            mfes = [safe_float(row["mfe_pct"]) for row in group_rows]
            mae_values = [safe_float(row["mae_pct"]) for row in group_rows]

            avg_5 = self.average(returns)
            avg_mfe = self.average(mfes)
            avg_mae = self.average(mae_values)
            edge = self._edge_ratio(avg_5, avg_mae)

            positive_sum = sum(v for v in returns if v > 0)
            negative_sum = sum(v for v in returns if v < 0)
            pf = self._profit_factor(positive_sum, negative_sum)

            continuation_count = sum(
                1 for row in group_rows if row["outcome_type"] == "CONTINUATION"
            )
            mean_reversion_count = sum(
                1 for row in group_rows if row["outcome_type"] == "MEAN_REVERSION"
            )
            neutral_count = sample_size - continuation_count - mean_reversion_count

            stats.append(
                {
                    "direction": direction,
                    "window_minutes": 60,
                    "similarity_basis": "burst_stats",
                    "sample_size": sample_size,
                    "win_rate": (
                        round(
                            (continuation_count + mean_reversion_count)
                            / sample_size
                            * 100,
                            2,
                        )
                        if sample_size
                        else 0
                    ),
                    "continuation_probability": (
                        round(continuation_count / sample_size * 100, 2)
                        if sample_size
                        else 0
                    ),
                    "mean_reversion_probability": (
                        round(mean_reversion_count / sample_size * 100, 2)
                        if sample_size
                        else 0
                    ),
                    "neutral_probability": (
                        round(neutral_count / sample_size * 100, 2)
                        if sample_size
                        else 0
                    ),
                    "avg_return_pct": avg_5,
                    "median_return_pct": self.median(returns),
                    "std_return_pct": 0.0,
                    "avg_mfe_pct": avg_mfe,
                    "avg_mae_pct": avg_mae,
                    "edge_ratio": edge,
                    "profit_factor": pf,
                    "created_at_ms": now_ms,
                }
            )

        for stat in stats:
            self.store.insert_liquidation_burst_stat(stat)
        return len(stats)


class LiquidationOutcomeTracker:
    def __init__(self, store: EventStore):
        self.store = store

    def calculate_outcome(
        self, event: Dict[str, Any], context: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        prices = context.get("prices", [])
        timestamps = context.get("timestamps", [])
        if len(prices) < 2 or len(timestamps) < 2:
            return None

        event_price = safe_float(event.get("event_price"))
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

        direction = event.get("direction")
        outcome = {
            "event_id": event["id"],
            "symbol": event["symbol"],
            "event_timestamp_ms": event["timestamp_ms"],
        }
        completed_windows = 0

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

            if direction == "SHORT_SQUEEZE":
                favorable = max(0.0, pct_change(event_price, high))
                adverse = min(0.0, pct_change(event_price, low))
                mean_reversion = abs(adverse)
            else:
                favorable = max(0.0, pct_change(event_price, low) * -1)
                adverse = max(0.0, pct_change(event_price, high))
                mean_reversion = adverse

            outcome[f"future_return_{window}m"] = round(future_return, 4)
            outcome[f"price_after_{window}m"] = round(close_price, 10)
            outcome[f"max_favorable_{window}m"] = round(favorable, 4)
            outcome[f"max_adverse_{window}m"] = round(adverse, 4)
            outcome[f"mean_reversion_{window}m"] = round(mean_reversion, 4)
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
                self.store.update_liquidation_event_status(event["id"], "EXPIRED")
            return False

        self.store.upsert_liquidation_outcome(event["id"], outcome)
        if outcome.get("completed_at_ms"):
            self.store.update_liquidation_event_status(event["id"], "COMPLETED")
            return True
        return False


class LiquidationDecisionOutcomeTracker:
    def __init__(self, store: EventStore):
        self.store = store

    def calculate_outcome_for_window(
        self, decision: Dict[str, Any], context: Dict[str, Any], window: int
    ) -> Optional[Dict[str, Any]]:
        prices = context.get("prices", [])
        highs = context.get("highs", []) or prices
        lows = context.get("lows", []) or prices
        timestamps = context.get("timestamps", [])
        if len(prices) < 2 or len(timestamps) < 2:
            return None

        entry_price = safe_float(decision.get("entry_price"))
        if entry_price <= 0:
            return None

        decision_ts = safe_float(decision.get("timestamp_ms"))
        post_event_prices = timed_prices_after_event(prices, timestamps, decision_ts)
        if not post_event_prices:
            return None

        latest_timestamp = post_event_prices[-1][0]
        age_minutes = int((latest_timestamp - decision_ts) // 60000)
        if age_minutes < window:
            return None

        window_end_ms = decision_ts + window * 60 * 1000
        window_prices = [
            price for ts, price in post_event_prices if ts <= window_end_ms
        ]
        window_highs = (
            [
                h
                for ts, h in timed_prices_after_event(highs, timestamps, decision_ts)
                if ts <= window_end_ms
            ]
            if highs
            else []
        )
        window_lows = (
            [
                low
                for ts, low in timed_prices_after_event(lows, timestamps, decision_ts)
                if ts <= window_end_ms
            ]
            if lows
            else []
        )
        if len(window_prices) < window:
            return None

        end_price = window_prices[window - 1]
        high = max(window_prices + window_highs) if window_highs else max(window_prices)
        low = min(window_prices + window_lows) if window_lows else min(window_prices)
        price_return = pct_change(entry_price, end_price)
        signal = str(decision.get("signal") or "WATCH").upper()

        if signal == "LONG":
            trade_return = price_return
            mfe = max(0.0, pct_change(entry_price, high))
            mae = min(0.0, pct_change(entry_price, low))
        elif signal == "SHORT":
            trade_return = -price_return
            mfe = max(0.0, pct_change(entry_price, low) * -1)
            mae = min(0.0, pct_change(entry_price, high) * -1)
        else:
            return None

        if trade_return > 0.05:
            outcome_type = "WIN"
        elif trade_return < -0.05:
            outcome_type = "LOSS"
        else:
            outcome_type = "FLAT"

        return {
            "decision_id": decision.get("id"),
            "event_id": decision.get("event_id"),
            "symbol": decision.get("symbol"),
            "signal": signal,
            "window_minutes": window,
            "entry_price": entry_price,
            "end_price": end_price,
            "price_return_pct": round(price_return, 4),
            "return_pct": round(trade_return, 4),
            "mfe_pct": round(mfe, 4),
            "mae_pct": round(mae, 4),
            "outcome_type": outcome_type,
            "completed_at_ms": time.time() * 1000,
            "created_at_ms": time.time() * 1000,
        }

    def process_decision_outcomes(
        self, decision: Dict[str, Any], context: Dict[str, Any]
    ) -> bool:
        inserted = 0
        for window in OUTCOME_WINDOWS:
            outcome = self.calculate_outcome_for_window(decision, context, window)
            if outcome:
                self.store.upsert_liquidation_decision_outcome(
                    decision.get("id"), outcome
                )
                inserted += 1

        if inserted == 0:
            age_minutes = (
                time.time() * 1000 - safe_float(decision.get("timestamp_ms"))
            ) / 60000
            if age_minutes > 150:
                self.store.update_liquidation_decision_status(
                    decision.get("id"), "EXPIRED"
                )
            return False

        if inserted == len(OUTCOME_WINDOWS):
            self.store.update_liquidation_decision_status(
                decision.get("id"), "COMPLETED"
            )
            return True
        return False


class LiquidationStatsEngine:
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
        mean_reversion_2: float,
        continuation_2: float,
        avg_return_60m: float,
    ) -> str:
        if sample_size < 20:
            return "LOW_SAMPLE"
        with_liquidation = (
            avg_return_60m > 0 if direction == "SHORT_SQUEEZE" else avg_return_60m < 0
        )
        against_liquidation = (
            avg_return_60m < 0 if direction == "SHORT_SQUEEZE" else avg_return_60m > 0
        )
        if continuation_2 >= 55 and with_liquidation:
            return "CONTINUATION"
        if mean_reversion_2 >= 55 and against_liquidation:
            return "MEAN_REVERSION"
        return "NO_EDGE"

    def rebuild(self) -> int:
        import sqlite3

        with self.store.connect() as conn:
            rows = conn.execute("""
                SELECT e.*, o.*
                FROM liquidation_events e
                JOIN liquidation_event_outcomes o ON o.event_id = e.id
                WHERE e.status = 'COMPLETED'
                """).fetchall()

        groups: Dict[tuple, List[sqlite3.Row]] = {}
        for row in rows:
            key = (
                row["direction"],
                row["liq_size_bucket"],
                row["liq_imbalance_bucket"],
                row["price_move_bucket"],
                row["volume_bucket"],
                row["oi_bucket"],
                row["market_cap_bucket"] or "unknown",
            )
            groups.setdefault(key, []).append(row)

        stats = []
        now_ms = time.time() * 1000
        for key, group_rows in groups.items():
            (
                direction,
                size_bucket,
                imbalance_bucket,
                price_bucket,
                vol_bucket,
                oi_bucket,
                cap_bucket,
            ) = key
            sample_size = len(group_rows)
            mean_reversions = [
                safe_float(row["mean_reversion_60m"]) for row in group_rows
            ]
            continuations = [safe_float(row["max_favorable_60m"]) for row in group_rows]
            return_15 = [safe_float(row["future_return_15m"]) for row in group_rows]
            return_60 = [safe_float(row["future_return_60m"]) for row in group_rows]
            adverse_60 = [safe_float(row["max_adverse_60m"]) for row in group_rows]
            favorable_60 = [safe_float(row["max_favorable_60m"]) for row in group_rows]
            mean_reversion_2 = self.probability(mean_reversions, 2)
            continuation_2 = self.probability(continuations, 2)
            continuation_count = sum(1 for value in continuations if value >= 1)
            mean_reversion_count = sum(1 for value in mean_reversions if value >= 1)
            avg_60 = self.average(return_60)

            stats.append(
                {
                    "direction": direction,
                    "liq_size_bucket": size_bucket,
                    "liq_imbalance_bucket": imbalance_bucket,
                    "price_move_bucket": price_bucket,
                    "volume_bucket": vol_bucket,
                    "oi_bucket": oi_bucket,
                    "market_cap_bucket": cap_bucket,
                    "stats_mode": "broad",
                    "sample_size": sample_size,
                    "continuation_count": continuation_count,
                    "mean_reversion_count": mean_reversion_count,
                    "continuation_probability": round(
                        continuation_count / sample_size * 100, 2
                    ),
                    "mean_reversion_probability": round(
                        mean_reversion_count / sample_size * 100, 2
                    ),
                    "prob_mean_reversion_1pct": self.probability(mean_reversions, 1),
                    "prob_mean_reversion_2pct": mean_reversion_2,
                    "prob_mean_reversion_3pct": self.probability(mean_reversions, 3),
                    "prob_continuation_1pct": self.probability(continuations, 1),
                    "prob_continuation_2pct": continuation_2,
                    "prob_continuation_3pct": self.probability(continuations, 3),
                    "avg_return_15m": self.average(return_15),
                    "avg_return_60m": avg_60,
                    "median_return_15m": self.median(return_15),
                    "median_return_60m": self.median(return_60),
                    "avg_max_adverse_60m": self.average(adverse_60),
                    "avg_max_favorable_60m": self.average(favorable_60),
                    "bias": self.bias(
                        direction,
                        sample_size,
                        mean_reversion_2,
                        continuation_2,
                        avg_60,
                    ),
                    "confidence": self.confidence(sample_size),
                    "updated_at_ms": now_ms,
                }
            )

        self.store.replace_liquidation_stats(stats)
        return len(stats)


class LiquidationBurstMigrator:
    def __init__(self, store: EventStore):
        self.store = store

    def migrate_events_to_bursts(self) -> Dict[str, Any]:
        with self.store.connect() as conn:
            rows = conn.execute("""
                SELECT * FROM liquidation_events
                ORDER BY symbol, direction, timestamp_ms
                """).fetchall()

        bursts_created = 0
        bursts_skipped = 0
        raw_notional_total = 0.0
        burst_notional_total = 0.0
        prev_ts = {}

        for row in rows:
            key = (row["symbol"], row["direction"])
            current_ts = safe_float(row["timestamp_ms"])

            burst = {
                "symbol": row["symbol"],
                "direction": row["direction"],
                "position_side": (
                    "Sell" if row["direction"] == "SHORT_SQUEEZE" else "Buy"
                ),
                "burst_start_ts_ms": current_ts,
                "burst_end_ts_ms": current_ts,
                "duration_ms": 0,
                "event_count": 1,
                "total_liq_usd": safe_float(row["total_liq_usd_5m"]),
                "max_single_liq_usd": safe_float(row["total_liq_usd_5m"]),
                "vwap_liq_price": safe_float(row["event_price"]),
                "price_at_start": safe_float(row["event_price"]),
                "price_at_end": safe_float(row["event_price"]),
                "price_change_during_burst_pct": 0.0,
                "event_price": safe_float(row["event_price"]),
                "source": "migration",
                "is_correlated_child": 0,
                "parent_burst_id": None,
                "status": "COMPLETED" if row["status"] == "COMPLETED" else "PENDING",
            }

            raw_notional_total += safe_float(row["total_liq_usd_5m"])
            self.store.insert_liquidation_burst(burst)
            burst_notional_total += safe_float(row["total_liq_usd_5m"])
            bursts_created += 1
            prev_ts[key] = current_ts

        audit = self.store.liquidation_burst_migration_audit("migration")
        return {
            "events_processed": len(rows),
            "bursts_created": bursts_created,
            "bursts_skipped": bursts_skipped,
            "raw_notional_total": raw_notional_total,
            "burst_notional_total": burst_notional_total,
            "audit": audit,
        }
