import time
from typing import Any, Dict, List, Optional

from data_quality import assess_history_timestamps, safe_float


def history_freshness(
    timestamps: List[float], window_minutes: int, now_ms: Optional[float] = None
) -> Dict[str, Any]:
    return assess_history_timestamps(timestamps, window_minutes, now_ms)


def volume_ratio_60m(volumes: List[float]) -> float:
    if len(volumes) < 65:
        return 0.0
    recent_volume = sum(volumes[-5:]) / 5
    baseline_volume = sum(volumes[-65:-5]) / 60
    return recent_volume / baseline_volume if baseline_volume > 0 else 0.0


def detect_price_move(
    symbol: str,
    context: Dict[str, Any],
    change_pct_threshold: float,
    window_minutes: int,
    min_volume_ratio: float = 0.0,
    now_ms: Optional[float] = None,
) -> Optional[Dict[str, Any]]:
    """Build a super alert when price moves enough inside the configured window."""
    if not context:
        return None

    quality = context.get("quality") or {}
    if quality and not quality.get("is_usable", False):
        return None

    realtime = context.get("realtime") or {}
    current_price = safe_float(realtime.get("last_price"))
    if current_price <= 0:
        return None

    freshness = history_freshness(context.get("timestamps", []), window_minutes, now_ms)
    if freshness["status"] != "fresh":
        return None

    prices = [
        safe_float(price)
        for price in context.get("prices", [])[-window_minutes:]
        if safe_float(price) > 0
    ]
    if len(prices) < max(2, window_minutes):
        return None

    volumes = [safe_float(volume) for volume in context.get("volumes", [])]
    volume_ratio = volume_ratio_60m(volumes)
    if min_volume_ratio > 0 and volume_ratio < min_volume_ratio:
        return None

    window_low = min(prices)
    window_high = max(prices)
    if window_low <= 0 or window_high <= 0:
        return None

    pump_pct = ((current_price - window_low) / window_low) * 100
    dump_pct = ((window_high - current_price) / window_high) * 100

    direction = None
    change_pct = 0.0
    reference_price = 0.0
    reasoning = []
    if pump_pct >= change_pct_threshold and pump_pct >= dump_pct:
        direction = "up"
        change_pct = pump_pct
        reference_price = window_low
        reasoning.append(
            f"Price up {change_pct:.2f}% from {window_minutes}m window low"
        )
    elif dump_pct >= change_pct_threshold:
        direction = "down"
        change_pct = dump_pct
        reference_price = window_high
        reasoning.append(
            f"Price down {change_pct:.2f}% from {window_minutes}m window high"
        )

    if not direction:
        return None

    timestamp = realtime.get("last_update") or now_ms or time.time() * 1000
    if timestamp < 1_000_000_000_000:
        timestamp = now_ms or time.time() * 1000

    return {
        "type": "super_alert",
        "symbol": symbol,
        "direction": direction,
        "change_pct": round(change_pct, 2),
        "score": round(change_pct, 2),
        "price": current_price,
        "reference_price": reference_price,
        "window_minutes": window_minutes,
        "volume_ratio_60m": round(volume_ratio, 4),
        "reference_age_minutes": freshness["latest_age_minutes"],
        "history_freshness_status": freshness["status"],
        "history_gap_count": freshness["gap_count"],
        "reference_window_start_ms": freshness.get("window_start_ms"),
        "reference_window_end_ms": freshness.get("window_end_ms"),
        "timestamp": timestamp,
        "reasoning": reasoning,
    }


async def cooldown_allows(
    redis_client: Any, alert: Dict[str, Any], cooldown_minutes: int
) -> bool:
    """Return True once per symbol/direction during the cooldown window."""
    symbol = alert.get("symbol")
    direction = alert.get("direction")
    if not symbol or not direction:
        return False

    key = f"super_alert:last:{symbol}:{direction}"
    ttl_seconds = max(1, int(cooldown_minutes * 60))
    stored = await redis_client.set(
        key, str(alert.get("timestamp", "")), ex=ttl_seconds, nx=True
    )
    return bool(stored)


async def check_super_alert(
    storage: Any,
    symbol: str,
    change_pct_threshold: float,
    window_minutes: int,
    cooldown_minutes: int,
    min_volume_ratio: float = 0.0,
) -> Optional[Dict[str, Any]]:
    context = await storage.get_context(symbol)
    alert = detect_price_move(
        symbol,
        context,
        change_pct_threshold,
        window_minutes,
        min_volume_ratio=min_volume_ratio,
    )
    if not alert:
        return None

    if not await cooldown_allows(storage.redis, alert, cooldown_minutes):
        return None

    return alert
