import json
import time
from typing import Any, Dict, List, Optional

from config import (
    BTC_IMPULSE_BASKET_SIZE,
    BTC_IMPULSE_COOLDOWN_MINUTES,
    BTC_IMPULSE_MIN_ALT_EXCESS_PCT,
    BTC_IMPULSE_STOP_LOSS_PCT,
    BTC_IMPULSE_TAKE_PROFIT_PCT,
    BTC_IMPULSE_THRESHOLD_PCT,
    BTC_IMPULSE_WINDOW,
    logger,
)
from data_quality import assess_context_quality, safe_float
from event_store import EventStore
from relative_strength import BTC_SYMBOL, WINDOW_MINUTES, normalize_window, percent_change, volume_ratio
from statistical_events import (
    event_quality_fields,
    pct_change,
    timed_prices_after_event,
)

OUTCOME_WINDOWS = (5, 15, 30, 60)


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True)


def current_price(context: Dict[str, Any]) -> float:
    realtime = context.get("realtime") or {}
    prices = context.get("prices") or []
    return safe_float(realtime.get("last_price"), prices[-1] if prices else 0.0)


def latest_timestamp(context: Dict[str, Any]) -> float:
    realtime = context.get("realtime") or {}
    timestamps = context.get("timestamps") or []
    return safe_float(
        realtime.get("last_update"),
        timestamps[-1] if timestamps else time.time() * 1000,
    )


class BtcImpulseDetector:
    def __init__(self, store: EventStore):
        self.store = store

    def maybe_create_event(
        self, contexts: Dict[str, Dict[str, Any]], symbols: List[str]
    ) -> Optional[Dict[str, Any]]:
        window = normalize_window(BTC_IMPULSE_WINDOW)
        window_minutes = WINDOW_MINUTES[window]
        btc_context = contexts.get(BTC_SYMBOL) or {}
        btc_timestamps = btc_context.get("timestamps") or []
        btc_prices = btc_context.get("prices") or []
        btc_change, error = percent_change(btc_timestamps, btc_prices, window_minutes)
        if btc_change is None:
            logger.debug(f"Skipped BTC impulse event: BTC change unavailable {error}")
            return None
        if btc_change < BTC_IMPULSE_THRESHOLD_PCT:
            return None

        event_timestamp_ms = latest_timestamp(btc_context)
        cooldown_since = event_timestamp_ms - BTC_IMPULSE_COOLDOWN_MINUTES * 60_000
        if self.store.has_recent_btc_impulse_event(
            window, cooldown_since, statuses=("PENDING", "COMPLETED")
        ):
            return None

        btc_quality = assess_context_quality(
            BTC_SYMBOL,
            btc_context,
            min_history_points=window_minutes + 1,
            now_ms=time.time() * 1000,
        )
        if not btc_quality["is_usable"]:
            logger.debug(
                f"Skipped BTC impulse event due to BTC quality: "
                f"{btc_quality.get('skip_reasons', [])}"
            )
            return None

        event = {
            "timestamp_ms": event_timestamp_ms,
            "btc_window": window,
            "window_minutes": window_minutes,
            "btc_change_pct": round(btc_change, 4),
            "btc_price": current_price(btc_context),
            "market_regime": "BTC_UP_IMPULSE",
            **event_quality_fields(btc_quality),
        }
        event_id = self.store.insert_btc_impulse_event(event)
        event["id"] = event_id

        alt_rows = self.create_alt_snapshots(
            event_id, event_timestamp_ms, btc_change, window_minutes, contexts, symbols
        )
        self.create_initial_basket(event_id, alt_rows)
        logger.info(
            f"BTC impulse event created id={event_id} window={window} "
            f"btc_change={btc_change:.2f}% alt_snapshots={len(alt_rows)}"
        )
        return event

    def create_alt_snapshots(
        self,
        event_id: int,
        event_timestamp_ms: float,
        btc_change: float,
        window_minutes: int,
        contexts: Dict[str, Dict[str, Any]],
        symbols: List[str],
    ) -> List[Dict[str, Any]]:
        rows = []
        for symbol in symbols:
            if symbol == BTC_SYMBOL or not symbol.endswith("USDT"):
                continue
            context = contexts.get(symbol) or {}
            quality = assess_context_quality(
                symbol,
                context,
                min_history_points=window_minutes + 1,
                now_ms=time.time() * 1000,
            )
            if not quality["is_usable"]:
                continue
            price = current_price(context)
            if price <= 0:
                continue

            timestamps = context.get("timestamps") or []
            prices = context.get("prices") or []
            alt_change, _ = percent_change(timestamps, prices, window_minutes)
            if alt_change is None:
                continue
            excess = alt_change - btc_change
            vol_ratio = volume_ratio(timestamps, context.get("volumes") or [], window_minutes)
            quality_fields = event_quality_fields(quality)
            row = {
                "impulse_event_id": event_id,
                "symbol": symbol,
                "event_timestamp_ms": event_timestamp_ms,
                "entry_price": price,
                "entry_alt_change_pct": round(alt_change, 4),
                "entry_excess_return_pct": round(excess, 4),
                "volume_ratio": round(vol_ratio, 4) if vol_ratio is not None else None,
                "data_quality_is_usable": quality_fields["data_quality_is_usable"],
                "data_quality_skip_reasons": quality_fields["data_quality_skip_reasons"],
                "data_quality_snapshot": quality_fields["data_quality_snapshot"],
            }
            self.store.upsert_btc_impulse_alt_outcome(row)
            rows.append(row)
        return rows

    def create_initial_basket(self, event_id: int, alt_rows: List[Dict[str, Any]]) -> None:
        candidates = [
            row
            for row in sorted(
                alt_rows,
                key=lambda item: (
                    safe_float(item.get("entry_excess_return_pct")),
                    safe_float(item.get("entry_alt_change_pct")),
                ),
                reverse=True,
            )
            if safe_float(row.get("entry_excess_return_pct")) >= BTC_IMPULSE_MIN_ALT_EXCESS_PCT
        ][: max(1, BTC_IMPULSE_BASKET_SIZE)]

        if not candidates:
            return

        symbols = [row["symbol"] for row in candidates]
        weight = round(1 / len(symbols), 6)
        weights = {symbol: weight for symbol in symbols}
        self.store.upsert_btc_impulse_basket(
            {
                "impulse_event_id": event_id,
                "strategy_name": "equal_weight_excess",
                "basket_candidates": dumps(symbols),
                "basket_weights": dumps(weights),
            }
        )


class BtcImpulseOutcomeTracker:
    def __init__(self, store: EventStore):
        self.store = store

    def process_event(
        self, event: Dict[str, Any], contexts: Dict[str, Dict[str, Any]]
    ) -> bool:
        rows = self.store.get_btc_impulse_alt_outcomes(event["id"])
        completed_count = 0
        for row in rows:
            context = contexts.get(row["symbol"]) or {}
            outcome = self.calculate_alt_outcome(row, context)
            if not outcome:
                continue
            self.store.upsert_btc_impulse_alt_outcome(outcome)
            if outcome.get("status") == "COMPLETED":
                completed_count += 1

        self.update_baskets(event["id"])
        latest_age_minutes = (time.time() * 1000 - event["timestamp_ms"]) / 60000
        if rows and completed_count == len(rows):
            self.store.update_btc_impulse_event_status(event["id"], "COMPLETED")
            return True
        if latest_age_minutes > 90:
            self.store.update_btc_impulse_event_status(event["id"], "EXPIRED")
        return False

    def calculate_alt_outcome(
        self, row: Dict[str, Any], context: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        prices = context.get("prices") or []
        timestamps = context.get("timestamps") or []
        if len(prices) < 2 or len(timestamps) < 2:
            return None
        entry_price = safe_float(row.get("entry_price"))
        if entry_price <= 0:
            return None

        post_event = timed_prices_after_event(
            prices, timestamps, safe_float(row["event_timestamp_ms"])
        )
        if not post_event:
            return None

        latest_timestamp = post_event[-1][0]
        age_minutes = int((latest_timestamp - row["event_timestamp_ms"]) // 60000)
        if age_minutes <= 0:
            return None

        outcome = dict(row)
        completed_windows = 0
        all_prices = []
        for window in OUTCOME_WINDOWS:
            if age_minutes < window:
                continue
            window_end_ms = row["event_timestamp_ms"] + window * 60_000
            window_prices = [
                price for timestamp, price in post_event if timestamp <= window_end_ms
            ]
            if len(window_prices) < window:
                continue
            all_prices.extend(window_prices)
            outcome[f"return_{window}m"] = round(pct_change(entry_price, window_prices[window - 1]), 4)
            completed_windows += 1

        if completed_windows == 0:
            return None
        if all_prices:
            outcome["max_favorable_move"] = round(
                max(0.0, pct_change(entry_price, max(all_prices))), 4
            )
            outcome["max_adverse_move"] = round(
                min(0.0, pct_change(entry_price, min(all_prices))), 4
            )
        if completed_windows == len(OUTCOME_WINDOWS):
            outcome["status"] = "COMPLETED"
        outcome["updated_at_ms"] = time.time() * 1000
        return outcome

    def update_baskets(self, event_id: int) -> None:
        outcomes = {
            row["symbol"]: row for row in self.store.get_btc_impulse_alt_outcomes(event_id)
        }
        for basket in self.store.get_btc_impulse_baskets(event_id):
            candidates = json.loads(basket.get("basket_candidates") or "[]")
            weights = json.loads(basket.get("basket_weights") or "{}")
            if not candidates:
                continue

            update = dict(basket)
            completed_windows = 0
            for window in OUTCOME_WINDOWS:
                values = []
                for symbol in candidates:
                    row = outcomes.get(symbol) or {}
                    value = row.get(f"return_{window}m")
                    if value is None:
                        values = []
                        break
                    values.append(safe_float(value) * safe_float(weights.get(symbol)))
                if not values:
                    continue
                update[f"basket_return_{window}m"] = round(sum(values), 4)
                completed_windows += 1

            drawdowns = [
                safe_float((outcomes.get(symbol) or {}).get("max_adverse_move"))
                * safe_float(weights.get(symbol))
                for symbol in candidates
                if (outcomes.get(symbol) or {}).get("max_adverse_move") is not None
            ]
            if drawdowns:
                update["basket_max_drawdown"] = round(sum(drawdowns), 4)

            returns = [
                safe_float(update.get(f"basket_return_{window}m"))
                for window in OUTCOME_WINDOWS
                if update.get(f"basket_return_{window}m") is not None
            ]
            if returns:
                update["basket_take_profit_hit"] = int(
                    max(returns) >= BTC_IMPULSE_TAKE_PROFIT_PCT
                )
            if update.get("basket_max_drawdown") is not None:
                update["basket_stop_hit"] = int(
                    safe_float(update["basket_max_drawdown"]) <= BTC_IMPULSE_STOP_LOSS_PCT
                )
            if completed_windows == len(OUTCOME_WINDOWS):
                update["status"] = "COMPLETED"
            update["updated_at_ms"] = time.time() * 1000
            self.store.upsert_btc_impulse_basket(update)
