import time
from typing import Any, Dict, Optional


def safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def pct_change(start: float, end: float) -> float:
    if start <= 0:
        return 0.0
    return ((end - start) / start) * 100


def price_change_for_window(context: Dict[str, Any], window_minutes: int) -> float:
    prices = [safe_float(price) for price in context.get("prices", [])]
    timestamps = [safe_float(timestamp) for timestamp in context.get("timestamps", [])]
    realtime = context.get("realtime") or {}
    current_price = safe_float(realtime.get("last_price"))
    if current_price <= 0 or len(prices) < 2 or len(timestamps) < 2:
        return 0.0

    latest_timestamp = timestamps[-1]
    window_start = latest_timestamp - window_minutes * 60 * 1000
    reference_price = 0.0
    for timestamp, price in zip(timestamps, prices):
        if timestamp >= window_start and price > 0:
            reference_price = price
            break

    if reference_price <= 0 and len(prices) > window_minutes:
        reference_price = prices[-window_minutes - 1]
    return pct_change(reference_price, current_price)


def imbalance_ratio(numerator: float, denominator: float) -> float:
    if numerator <= 0:
        return 0.0
    if denominator <= 0:
        return numerator
    return numerator / denominator


def detect_liquidation_alert(
    symbol: str,
    market_context: Dict[str, Any],
    liquidation_context: Dict[str, Any],
    min_total_usd: float,
    min_imbalance_ratio: float,
    min_price_change_pct: float,
    window_minutes: int,
    now_ms: Optional[float] = None,
) -> Optional[Dict[str, Any]]:
    quality = market_context.get("quality") or {}
    if quality and not quality.get("is_usable", False):
        return None

    realtime = market_context.get("realtime") or {}
    current_price = safe_float(realtime.get("last_price"))
    if current_price <= 0:
        return None

    long_liq_usd = safe_float(liquidation_context.get("long_liq_usd"))
    short_liq_usd = safe_float(liquidation_context.get("short_liq_usd"))
    total_liq_usd = long_liq_usd + short_liq_usd
    if total_liq_usd < min_total_usd:
        return None

    price_change_pct = price_change_for_window(market_context, window_minutes)
    if abs(price_change_pct) < min_price_change_pct:
        return None

    status = None
    direction = None
    reason = None
    ratio = 0.0
    if short_liq_usd > long_liq_usd * min_imbalance_ratio and price_change_pct > 0:
        status = "BULLISH"
        direction = "up"
        reason = "Short liquidations are surging"
        ratio = imbalance_ratio(short_liq_usd, long_liq_usd)
    elif long_liq_usd > short_liq_usd * min_imbalance_ratio and price_change_pct < 0:
        status = "BEARISH"
        direction = "down"
        reason = "Long liquidations are surging"
        ratio = imbalance_ratio(long_liq_usd, short_liq_usd)

    if not status:
        return None

    timestamp = safe_float(realtime.get("last_update")) or now_ms or time.time() * 1000
    if timestamp < 1_000_000_000_000:
        timestamp = now_ms or time.time() * 1000

    return {
        "type": "liquidation_alert",
        "symbol": symbol,
        "status": status,
        "direction": direction,
        "score": round(abs(price_change_pct) + min(100.0, ratio * 10), 2),
        "price": current_price,
        "price_change_5m_pct": round(price_change_pct, 4),
        "long_liq_usd": round(long_liq_usd, 2),
        "short_liq_usd": round(short_liq_usd, 2),
        "total_liq_usd": round(total_liq_usd, 2),
        "imbalance_ratio": round(ratio, 4),
        "window_minutes": window_minutes,
        "timestamp": timestamp,
        "reasoning": [reason],
    }


async def cooldown_allows(
    redis_client: Any, alert: Dict[str, Any], cooldown_minutes: int
) -> bool:
    symbol = alert.get("symbol")
    status = alert.get("status")
    if not symbol or not status:
        return False
    key = f"liquidation_alert:last:{symbol}:{status}"
    ttl_seconds = max(1, int(cooldown_minutes * 60))
    stored = await redis_client.set(
        key, str(alert.get("timestamp", "")), ex=ttl_seconds, nx=True
    )
    return bool(stored)


async def check_liquidation_alert(
    storage: Any,
    symbol: str,
    min_total_usd: float,
    min_imbalance_ratio: float,
    min_price_change_pct: float,
    window_minutes: int,
    cooldown_minutes: int,
) -> Optional[Dict[str, Any]]:
    market_context = await storage.get_context(symbol)
    liquidation_context = await storage.get_liquidation_context(symbol, window_minutes)
    alert = detect_liquidation_alert(
        symbol,
        market_context,
        liquidation_context,
        min_total_usd=min_total_usd,
        min_imbalance_ratio=min_imbalance_ratio,
        min_price_change_pct=min_price_change_pct,
        window_minutes=window_minutes,
    )
    if not alert:
        return None
    if not await cooldown_allows(storage.redis, alert, cooldown_minutes):
        return None
    return alert
