from typing import Any, Dict, List, Optional

from config import (
    LIQUIDATION_AI_CONTINUATION_THRESHOLD,
    LIQUIDATION_AI_EDGE_RATIO_MIN,
    LIQUIDATION_AI_MAX_DEPTH_DROP_PCT,
    LIQUIDATION_AI_MAX_SPREAD_PCT,
    LIQUIDATION_AI_MEAN_REVERSION_THRESHOLD,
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
    avg_mae = _safe_float(stats.get("avg_mae_pct"))
    avg_return = _safe_float(stats.get("avg_return_pct"))

    edge = abs(avg_return) / abs(avg_mae) if abs(avg_mae) > 1e-6 else 0
    if edge < LIQUIDATION_AI_EDGE_RATIO_MIN:
        warnings.append(
            f"Edge ratio {edge:.2f} below minimum {LIQUIDATION_AI_EDGE_RATIO_MIN}"
        )

    spread = _safe_float(event.get("spread_pct"))
    if spread and spread > LIQUIDATION_AI_MAX_SPREAD_PCT:
        warnings.append(
            f"Spread {spread:.2f}% exceeds limit {LIQUIDATION_AI_MAX_SPREAD_PCT}%"
        )

    depth_drop = _safe_float(event.get("depth_drop_pct"))
    if depth_drop and depth_drop > LIQUIDATION_AI_MAX_DEPTH_DROP_PCT:
        warnings.append(
            f"Depth drop {depth_drop:.1f}% exceeds limit {LIQUIDATION_AI_MAX_DEPTH_DROP_PCT}%"
        )

    return warnings


def _confidence(sample_size: int, probability: float) -> str:
    if sample_size >= 50 and probability >= 65:
        return "HIGH"
    if sample_size >= 20:
        return "MEDIUM"
    return "LOW"


def _signal_for_mode(direction: str, mode: str) -> str:
    if mode == "CONTINUATION":
        return "LONG" if direction == "SHORT_SQUEEZE" else "SHORT"
    if mode == "MEAN_REVERSION":
        return "SHORT" if direction == "SHORT_SQUEEZE" else "LONG"
    return "WATCH"


def _expected_return_sign_ok(direction: str, mode: str, median_return: float) -> bool:
    if abs(median_return) < 1e-6:
        return False
    if direction == "SHORT_SQUEEZE":
        return median_return > 0 if mode == "CONTINUATION" else median_return < 0
    if direction == "LONG_FLUSH":
        return median_return < 0 if mode == "CONTINUATION" else median_return > 0
    return False


def _reward_risk(stats: Dict[str, Any]) -> float:
    explicit = _safe_float(stats.get("expected_reward_risk"))
    if explicit > 0:
        return explicit
    favorable = abs(
        _safe_float(stats.get("avg_max_favorable_60m") or stats.get("avg_mfe_pct"))
    )
    adverse = abs(
        _safe_float(stats.get("avg_max_adverse_60m") or stats.get("avg_mae_pct"))
    )
    if adverse <= 1e-6:
        return 0.0
    return favorable / adverse


def _edge_ratio(stats: Dict[str, Any]) -> float:
    explicit = _safe_float(stats.get("edge_ratio"))
    if explicit > 0:
        return explicit
    median_return = abs(
        _safe_float(stats.get("median_return_60m") or stats.get("median_return_pct"))
    )
    adverse = abs(
        _safe_float(stats.get("avg_max_adverse_60m") or stats.get("avg_mae_pct"))
    )
    if adverse <= 1e-6:
        return 0.0
    return median_return / adverse


def _build_decision(
    *,
    signal: str,
    mode: str,
    confidence: str,
    reason: str,
    event: Dict[str, Any],
    stats: Dict[str, Any],
    risk_notes: Optional[List[str]] = None,
    edge_score: float = 0.0,
) -> Dict[str, Any]:
    risk_notes = risk_notes or []
    return {
        "signal": signal,
        "mode": mode,
        "bias": mode,
        "confidence": confidence,
        "edge_score": round(edge_score, 2),
        "symbol": event.get("symbol"),
        "direction": event.get("direction"),
        "entry_price": event.get("event_price"),
        "expected_window": "60m",
        "sample_size": int(stats.get("sample_size") or 0),
        "stats_mode": stats.get("stats_mode"),
        "continuation_probability": _safe_float(stats.get("continuation_probability")),
        "mean_reversion_probability": _safe_float(
            stats.get("mean_reversion_probability")
        ),
        "median_return_60m": _safe_float(
            stats.get("median_return_60m") or stats.get("median_return_pct")
        ),
        "avg_max_adverse_60m": _safe_float(
            stats.get("avg_max_adverse_60m") or stats.get("avg_mae_pct")
        ),
        "avg_max_favorable_60m": _safe_float(
            stats.get("avg_max_favorable_60m") or stats.get("avg_mfe_pct")
        ),
        "edge_ratio": round(_edge_ratio(stats), 4),
        "expected_reward_risk": round(_reward_risk(stats), 4),
        "reason": reason,
        "risk_notes": risk_notes,
        "warnings": risk_notes,
        "exhaustion_score": _safe_float(event.get("exhaustion_score")),
        "exhaustion_state": event.get("exhaustion_state"),
        "relative_strength_value": _safe_float(event.get("relative_strength_value")),
        "relative_strength_state": event.get("relative_strength_state"),
    }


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
    edge_ratio = _edge_ratio(stats)
    reward_risk = _reward_risk(stats)
    direction = str(event.get("direction") or "")
    risk_notes = []

    if sample_size < 20:
        return _build_decision(
            signal="WATCH",
            mode="INSUFFICIENT_HISTORY",
            confidence="LOW",
            reason="Not enough completed similar liquidation events.",
            event=event,
            stats=stats,
        )

    low_win_rate = win_rate > 0 and win_rate < 60
    low_edge = edge_ratio < LIQUIDATION_AI_EDGE_RATIO_MIN
    low_reward_risk = reward_risk > 0 and reward_risk < LIQUIDATION_AI_EDGE_RATIO_MIN

    mode = "NO_EDGE"
    reason = "No statistical edge over configured thresholds."
    probability = max(continuation, mean_reversion)

    if continuation >= continuation_threshold:
        mode = "CONTINUATION"
        if low_win_rate:
            risk_notes.append(f"Win rate {win_rate:.1f}% below threshold")
        if low_edge:
            risk_notes.append(
                f"Edge ratio {edge_ratio:.2f} below minimum {LIQUIDATION_AI_EDGE_RATIO_MIN}"
            )
        if low_reward_risk:
            risk_notes.append(
                f"Reward/risk {reward_risk:.2f} below minimum {LIQUIDATION_AI_EDGE_RATIO_MIN}"
            )
        median_return = _safe_float(
            stats.get("median_return_60m") or stats.get("median_return_pct")
        )
        if median_return and not _expected_return_sign_ok(
            direction, mode, median_return
        ):
            risk_notes.append(
                "Median return direction conflicts with continuation mode"
            )
        if not risk_notes:
            reason = f"Continuation probability {continuation:.2f}% with acceptable risk profile."
        else:
            mode = "BAD_RISK_REWARD"
            reason = "Risk filters triggered."
    elif mean_reversion >= mean_reversion_threshold:
        mode = "MEAN_REVERSION"
        if low_win_rate:
            risk_notes.append(f"Win rate {win_rate:.1f}% below threshold")
        if low_edge:
            risk_notes.append(
                f"Edge ratio {edge_ratio:.2f} below minimum {LIQUIDATION_AI_EDGE_RATIO_MIN}"
            )
        if low_reward_risk:
            risk_notes.append(
                f"Reward/risk {reward_risk:.2f} below minimum {LIQUIDATION_AI_EDGE_RATIO_MIN}"
            )
        median_return = _safe_float(
            stats.get("median_return_60m") or stats.get("median_return_pct")
        )
        if median_return and not _expected_return_sign_ok(
            direction, mode, median_return
        ):
            risk_notes.append(
                "Median return direction conflicts with mean reversion mode"
            )
        if not risk_notes:
            reason = f"Mean reversion probability {mean_reversion:.2f}% with acceptable risk profile."
        else:
            mode = "BAD_RISK_REWARD"
            reason = "Risk filters triggered."

    signal = _signal_for_mode(direction, mode)
    confidence = _confidence(sample_size, probability)
    if signal == "WATCH" and mode == "NO_EDGE":
        confidence = "LOW"

    probability_edge = max(0.0, probability - 50)
    edge_score = (
        probability_edge + min(25.0, edge_ratio * 10) + min(25.0, reward_risk * 5)
    )
    if stats.get("stats_mode") == "strict":
        edge_score += 5

    exhaustion_state = str(event.get("exhaustion_state") or "LOW")
    exhaustion_score = _safe_float(event.get("exhaustion_score"))
    if signal in {"LONG", "SHORT"} and mode == "MEAN_REVERSION":
        if exhaustion_state == "HIGH":
            edge_score += 8
        elif exhaustion_state == "MEDIUM":
            edge_score += 4
    elif signal in {"LONG", "SHORT"} and mode == "CONTINUATION":
        if exhaustion_state == "HIGH":
            risk_notes.append("High exhaustion weakens continuation setup")
            edge_score -= 8

    relative_strength_state = str(event.get("relative_strength_state") or "UNKNOWN")
    if signal == "LONG":
        if relative_strength_state in {"LEADER", "POSITIVE"}:
            edge_score += 5 if relative_strength_state == "LEADER" else 2
        elif relative_strength_state == "LAGGARD":
            risk_notes.append("Relative strength is weak for LONG setup")
            edge_score -= 5
    elif signal == "SHORT":
        if relative_strength_state == "LAGGARD":
            edge_score += 5
        elif relative_strength_state in {"LEADER", "POSITIVE"}:
            risk_notes.append("Relative strength is strong against SHORT setup")
            edge_score -= 5

    if exhaustion_score >= 70 and mode == "MEAN_REVERSION" and confidence == "MEDIUM":
        confidence = "HIGH"
    if risk_notes:
        edge_score -= min(30, len(risk_notes) * 10)

    return _build_decision(
        signal=signal,
        mode=mode,
        confidence=confidence,
        reason=reason,
        event=event,
        stats=stats,
        risk_notes=risk_notes,
        edge_score=max(0.0, edge_score),
    )
