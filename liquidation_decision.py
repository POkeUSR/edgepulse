from typing import Any, Dict, List

from config import (
    LIQUIDATION_AI_CONTINUATION_THRESHOLD,
    LIQUIDATION_AI_EDGE_RATIO_MIN,
    LIQUIDATION_AI_HIGH_CONF_MIN_USD,
    LIQUIDATION_AI_MAX_DEPTH_DROP_PCT,
    LIQUIDATION_AI_MAX_SPREAD_PCT,
    LIQUIDATION_AI_MEAN_REVERSION_THRESHOLD,
    LIQUIDATION_AI_WIN_RATE_THRESHOLD,
)


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _collect_warnings(event: Dict[str, Any], stats: Dict[str, Any]) -> List[str]:
    warnings = []
    sample_size = int(stats.get("sample_size") or 0)
    avg_mae = _safe_float(stats.get("avg_mae_pct"))
    avg_return = _safe_float(stats.get("avg_return_pct"))

    edge = abs(avg_return) / abs(avg_mae) if abs(avg_mae) > 1e-6 else 0
    if edge < LIQUIDATION_AI_EDGE_RATIO_MIN:
        warnings.append(f"Edge ratio {edge:.2f} below minimum {LIQUIDATION_AI_EDGE_RATIO_MIN}")

    spread = _safe_float(event.get("spread_pct"))
    if spread and spread > LIQUIDATION_AI_MAX_SPREAD_PCT:
        warnings.append(f"Spread {spread:.2f}% exceeds limit {LIQUIDATION_AI_MAX_SPREAD_PCT}%")

    depth_drop = _safe_float(event.get("depth_drop_pct"))
    if depth_drop and depth_drop > LIQUIDATION_AI_MAX_DEPTH_DROP_PCT:
        warnings.append(f"Depth drop {depth_drop:.1f}% exceeds limit {LIQUIDATION_AI_MAX_DEPTH_DROP_PCT}%")

    return warnings


def decide_liquidation_signal(
    event: Dict[str, Any],
    stats: Dict[str, Any],
    continuation_threshold: float = LIQUIDATION_AI_CONTINUATION_THRESHOLD,
    mean_reversion_threshold: float = LIQUIDATION_AI_MEAN_REVERSION_THRESHOLD,
) -> Dict[str, Any]:
    sample_size = int(stats.get("sample_size") or 0)
    continuation = _safe_float(stats.get("continuation_probability"))
    mean_reversion = _safe_float(stats.get("mean_reversion_probability"))
    win_rate = _safe_float(stats.get("win_rate"))
    edge_ratio = _safe_float(stats.get("edge_ratio"))
    direction = str(event.get("direction") or "")
    warnings = []

    if sample_size < 20:
        return {
            "signal": "WATCH",
            "bias": "LOW_SAMPLE",
            "confidence": "LOW",
            "reason": "Not enough completed similar liquidation events.",
            "warnings": [],
        }

    low_win_rate = win_rate > 0 and win_rate < 60
    low_edge = edge_ratio > 0 and edge_ratio < 1.0

    signal = "WATCH"
    bias = "NO_EDGE"
    reason = "No statistical edge over configured thresholds."

    if continuation >= continuation_threshold:
        bias = "CONTINUATION"
        signal = "BUY" if direction == "SHORT_SQUEEZE" else "SELL"
        if low_win_rate:
            warnings.append(f"Win rate {win_rate:.1f}% below threshold")
        if low_edge:
            warnings.append(f"Edge ratio {edge_ratio:.2f} below minimum")
        if not warnings:
            reason = f"Continuation probability {continuation:.2f}% with acceptable risk profile."
        else:
            signal = "WATCH"
            bias = "NO_EDGE"
            reason = "Risk filters triggered."
    elif mean_reversion >= mean_reversion_threshold:
        bias = "MEAN_REVERSION"
        signal = "SELL" if direction == "SHORT_SQUEEZE" else "BUY"
        if low_win_rate:
            warnings.append(f"Win rate {win_rate:.1f}% below threshold")
        if low_edge:
            warnings.append(f"Edge ratio {edge_ratio:.2f} below minimum")
        if not warnings:
            reason = f"Mean reversion probability {mean_reversion:.2f}% with acceptable risk profile."
        else:
            signal = "WATCH"
            bias = "NO_EDGE"
            reason = "Risk filters triggered."

    confidence = "LOW"
    if sample_size >= 50 and max(continuation, mean_reversion) >= 65:
        confidence = "HIGH"
    elif sample_size >= 20:
        confidence = "MEDIUM"

    return {
        "signal": signal,
        "bias": bias,
        "confidence": confidence,
        "reason": reason,
        "warnings": warnings,
    }
