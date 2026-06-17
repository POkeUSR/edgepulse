import time
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional

MAX_HISTORY_GAP_MS = 150_000
MAX_HISTORY_STALENESS_MS = 120_000
MAX_REALTIME_STALENESS_MS = 180_000
RECENT_HISTORY_CHECK_POINTS = 10


def safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


@dataclass
class DataQualityReport:
    symbol: str
    is_usable: bool
    last_update_age_ms: Optional[float]
    history_latest_age_ms: Optional[float]
    history_fresh: bool
    history_monotonic: bool
    history_gap_count: int
    history_lengths_aligned: bool
    has_depth: bool
    has_enough_history: bool
    history_points: int
    skip_reasons: List[str]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def assess_history_timestamps(
    timestamps: List[Any],
    required_points: int,
    now_ms: Optional[float] = None,
) -> Dict[str, Any]:
    now = now_ms or time.time() * 1000
    values = [safe_float(value) for value in timestamps if safe_float(value) > 0]
    window = values[-required_points:] if required_points > 0 else values

    if len(window) < max(2, required_points):
        return {
            "status": "insufficient",
            "fresh": False,
            "monotonic": True,
            "gap_count": 0,
            "latest_age_ms": None,
            "latest_age_minutes": None,
            "window_start_ms": None,
            "window_end_ms": None,
        }

    gap_count = 0
    monotonic = True
    for previous, current in zip(window, window[1:]):
        if current <= previous:
            monotonic = False
        if current - previous > MAX_HISTORY_GAP_MS:
            gap_count += 1

    latest_age_ms = now - window[-1]
    fresh = latest_age_ms <= MAX_HISTORY_STALENESS_MS

    if not monotonic:
        status = "non_monotonic"
    elif gap_count:
        status = "gapped"
    elif not fresh:
        status = "stale"
    else:
        status = "fresh"

    return {
        "status": status,
        "fresh": fresh,
        "monotonic": monotonic,
        "gap_count": gap_count,
        "latest_age_ms": latest_age_ms,
        "latest_age_minutes": round(latest_age_ms / 60000, 2),
        "window_start_ms": window[0],
        "window_end_ms": window[-1],
    }


def assess_context_quality(
    symbol: str,
    context: Dict[str, Any],
    min_history_points: int = 2,
    now_ms: Optional[float] = None,
) -> Dict[str, Any]:
    now = now_ms or time.time() * 1000
    context = context or {}
    realtime = context.get("realtime") or {}
    prices = context.get("prices") or []
    volumes = context.get("volumes") or []
    timestamps = context.get("timestamps") or []

    skip_reasons: List[str] = []
    last_update = safe_float(realtime.get("last_update"))
    last_update_age_ms = now - last_update if last_update > 0 else None
    realtime_fresh = (
        last_update_age_ms is not None
        and last_update > 1_000_000_000_000
        and last_update_age_ms <= MAX_REALTIME_STALENESS_MS
    )
    if not realtime:
        skip_reasons.append("missing_realtime")
    elif not realtime_fresh:
        skip_reasons.append("realtime_stale")

    if safe_float(realtime.get("last_price")) <= 0 and not any(
        safe_float(price) > 0 for price in prices[-1:]
    ):
        skip_reasons.append("missing_price")

    history_lengths = {
        "prices": len(prices),
        "volumes": len(volumes),
        "timestamps": len(timestamps),
    }
    base_length = history_lengths["prices"]
    history_lengths_aligned = all(
        length == base_length for length in history_lengths.values()
    )
    if not history_lengths_aligned:
        skip_reasons.append("history_lengths_misaligned")

    history_points = min(history_lengths.values()) if history_lengths else 0
    has_enough_history = history_points >= min_history_points
    if not has_enough_history:
        skip_reasons.append("insufficient_history")

    history_check_points = max(
        min_history_points,
        min(len(timestamps), RECENT_HISTORY_CHECK_POINTS),
    )
    history = assess_history_timestamps(timestamps, history_check_points, now)
    if history["status"] == "stale":
        skip_reasons.append("history_stale")
    elif history["status"] == "gapped":
        skip_reasons.append("history_gapped")
    elif history["status"] == "non_monotonic":
        skip_reasons.append("history_non_monotonic")
    elif (
        history["status"] == "insufficient"
        and "insufficient_history" not in skip_reasons
    ):
        skip_reasons.append("insufficient_history")

    has_depth = (
        safe_float(realtime.get("bid_depth")) > 0
        and safe_float(realtime.get("ask_depth")) > 0
    )

    report = DataQualityReport(
        symbol=symbol,
        is_usable=not skip_reasons,
        last_update_age_ms=(
            round(last_update_age_ms, 2) if last_update_age_ms is not None else None
        ),
        history_latest_age_ms=(
            round(history["latest_age_ms"], 2)
            if history["latest_age_ms"] is not None
            else None
        ),
        history_fresh=history["status"] == "fresh",
        history_monotonic=history["monotonic"],
        history_gap_count=history["gap_count"],
        history_lengths_aligned=history_lengths_aligned,
        has_depth=has_depth,
        has_enough_history=has_enough_history,
        history_points=history_points,
        skip_reasons=skip_reasons,
    )
    return report.to_dict()
