from bisect import bisect_left
from typing import Any

from data_quality import assess_context_quality, safe_float


BTC_SYMBOL = "BTCUSDT"
WINDOW_MINUTES = {
    "5m": 5,
    "15m": 15,
    "1h": 60,
    "4h": 240,
    "24h": 1440,
}


def tradingview_url(symbol: str) -> str:
    return f"https://www.tradingview.com/chart/?symbol=BYBIT:{symbol}"


def normalize_window(window: str) -> str:
    return window if window in WINDOW_MINUTES else "15m"


def percent_change(
    timestamps: list[float], prices: list[float], window_minutes: int
) -> tuple[float | None, str | None]:
    if len(timestamps) != len(prices):
        return None, "history_lengths_misaligned"
    if len(timestamps) < 2:
        return None, "insufficient_history"

    values = [
        (safe_float(timestamp), safe_float(price))
        for timestamp, price in zip(timestamps, prices)
        if safe_float(timestamp) > 0 and safe_float(price) > 0
    ]
    if len(values) < 2:
        return None, "insufficient_history"

    clean_timestamps = [item[0] for item in values]
    clean_prices = [item[1] for item in values]
    target_timestamp = clean_timestamps[-1] - window_minutes * 60_000
    if clean_timestamps[0] > target_timestamp:
        return None, "insufficient_history"

    start_index = bisect_left(clean_timestamps, target_timestamp)

    if start_index >= len(clean_prices) - 1:
        return None, "insufficient_history"

    start_price = clean_prices[start_index]
    end_price = clean_prices[-1]
    if start_price <= 0:
        return None, "missing_price"

    return ((end_price - start_price) / start_price) * 100, None


def volume_ratio(
    timestamps: list[float], volumes: list[float], window_minutes: int
) -> float | None:
    if len(timestamps) != len(volumes):
        return None
    if len(timestamps) < 2:
        return None

    end_timestamp = safe_float(timestamps[-1])
    if end_timestamp <= 0:
        return None

    window_ms = window_minutes * 60_000
    current_start = end_timestamp - window_ms
    previous_start = end_timestamp - window_ms * 2
    current_volume = 0.0
    previous_volume = 0.0

    for timestamp, volume in zip(timestamps, volumes):
        ts = safe_float(timestamp)
        vol = safe_float(volume)
        if current_start < ts <= end_timestamp:
            current_volume += vol
        elif previous_start < ts <= current_start:
            previous_volume += vol

    if previous_volume <= 0:
        return None
    return current_volume / previous_volume


def build_relative_strength(
    contexts: dict[str, dict[str, Any]],
    *,
    symbols: list[str],
    window: str = "15m",
    min_alt_change: float = 5.0,
    min_excess: float = 3.0,
    limit: int = 50,
    now_ms: float | None = None,
) -> dict[str, Any]:
    normalized_window = normalize_window(window)
    window_minutes = WINDOW_MINUTES[normalized_window]
    limit = max(1, min(int(limit), 100))

    btc_context = contexts.get(BTC_SYMBOL) or {}
    btc_prices = btc_context.get("prices") or []
    btc_timestamps = btc_context.get("timestamps") or []
    btc_change, btc_error = percent_change(btc_timestamps, btc_prices, window_minutes)
    btc_quality = assess_context_quality(
        BTC_SYMBOL,
        btc_context,
        min_history_points=window_minutes + 1,
        now_ms=now_ms,
    )

    rows = []
    skipped = {}
    if btc_change is None:
        return {
            "window": normalized_window,
            "window_minutes": window_minutes,
            "generated_at": now_ms,
            "filters": {
                "min_alt_change": min_alt_change,
                "min_excess": min_excess,
                "limit": limit,
            },
            "summary": {
                "btc_symbol": BTC_SYMBOL,
                "btc_change_pct": None,
                "btc_quality": btc_quality,
                "leader": None,
                "leader_excess_return_pct": None,
                "average_excess_return_pct": None,
                "matched_count": 0,
                "evaluated_count": 0,
                "skipped": {btc_error or "btc_unavailable": 1},
            },
            "leaders": [],
        }

    evaluated_count = 0
    for symbol in symbols:
        if symbol == BTC_SYMBOL:
            continue
        if not symbol.endswith("USDT"):
            continue

        context = contexts.get(symbol) or {}
        quality = assess_context_quality(
            symbol,
            context,
            min_history_points=window_minutes + 1,
            now_ms=now_ms,
        )
        if not quality["is_usable"]:
            for reason in quality["skip_reasons"]:
                skipped[reason] = skipped.get(reason, 0) + 1
            continue

        evaluated_count += 1
        timestamps = context.get("timestamps") or []
        prices = context.get("prices") or []
        alt_change, error = percent_change(timestamps, prices, window_minutes)
        if alt_change is None:
            skipped[error or "unavailable_change"] = (
                skipped.get(error or "unavailable_change", 0) + 1
            )
            continue

        excess = alt_change - btc_change
        if alt_change < min_alt_change or excess < min_excess:
            continue

        ratio = alt_change / btc_change if btc_change > 0 else None
        realtime = context.get("realtime") or {}
        vol_ratio = volume_ratio(timestamps, context.get("volumes") or [], window_minutes)
        rows.append(
            {
                "symbol": symbol,
                "tradingview_url": tradingview_url(symbol),
                "window": normalized_window,
                "btc_change_pct": round(btc_change, 4),
                "alt_change_pct": round(alt_change, 4),
                "excess_return_pct": round(excess, 4),
                "outperformance_ratio": round(ratio, 4) if ratio is not None else None,
                "volume_ratio": round(vol_ratio, 4) if vol_ratio is not None else None,
                "last_price": safe_float(
                    realtime.get("last_price"), prices[-1] if prices else 0
                ),
                "quality": quality,
            }
        )

    rows.sort(
        key=lambda item: (item["excess_return_pct"], item["alt_change_pct"]),
        reverse=True,
    )
    matched_count = len(rows)
    average_excess = (
        sum(row["excess_return_pct"] for row in rows) / matched_count
        if matched_count
        else None
    )
    visible_rows = rows[:limit]
    for index, row in enumerate(visible_rows, start=1):
        row["rank"] = index

    leader = visible_rows[0] if visible_rows else None
    return {
        "window": normalized_window,
        "window_minutes": window_minutes,
        "generated_at": now_ms,
        "filters": {
            "min_alt_change": min_alt_change,
            "min_excess": min_excess,
            "limit": limit,
        },
        "summary": {
            "btc_symbol": BTC_SYMBOL,
            "btc_change_pct": round(btc_change, 4),
            "btc_quality": btc_quality,
            "leader": leader["symbol"] if leader else None,
            "leader_excess_return_pct": (
                leader["excess_return_pct"] if leader else None
            ),
            "average_excess_return_pct": (
                round(average_excess, 4) if average_excess is not None else None
            ),
            "matched_count": matched_count,
            "evaluated_count": evaluated_count,
            "skipped": skipped,
        },
        "leaders": visible_rows,
    }
