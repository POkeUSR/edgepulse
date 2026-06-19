import json
import sqlite3
import statistics
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional

from config import EVENT_DB_PATH, logger

EVENT_FIELDS = (
    "symbol",
    "timestamp_ms",
    "direction",
    "current_price",
    "price_change_5m",
    "price_change_15m",
    "price_change_30m",
    "volume_ratio_60m",
    "vwap_60m",
    "vwap_120m",
    "vwap_distance_60m_pct",
    "vwap_distance_120m_pct",
    "atr_15m_pct",
    "impulse_atr_15m",
    "open_interest",
    "open_interest_change_5m",
    "open_interest_change_15m",
    "open_interest_change_30m",
    "volume_bucket",
    "vwap_bucket",
    "oi_bucket",
    "oi_price_regime",
    "data_quality_is_usable",
    "data_quality_skip_reasons",
    "data_quality_snapshot",
    "data_quality_history_points",
    "data_quality_history_gap_count",
    "data_quality_last_update_age_ms",
    "data_quality_history_latest_age_ms",
    "status",
    "created_at_ms",
    "updated_at_ms",
)

OUTCOME_FIELDS = (
    "event_id",
    "symbol",
    "event_timestamp_ms",
    "future_return_5m",
    "future_return_15m",
    "future_return_30m",
    "future_return_60m",
    "future_return_120m",
    "max_favorable_5m",
    "max_favorable_15m",
    "max_favorable_30m",
    "max_favorable_60m",
    "max_favorable_120m",
    "max_adverse_5m",
    "max_adverse_15m",
    "max_adverse_30m",
    "max_adverse_60m",
    "max_adverse_120m",
    "pullback_or_bounce_5m",
    "pullback_or_bounce_15m",
    "pullback_or_bounce_30m",
    "pullback_or_bounce_60m",
    "pullback_or_bounce_120m",
    "outcome_data_quality_is_usable",
    "outcome_data_quality_skip_reasons",
    "outcome_data_quality_snapshot",
    "outcome_data_quality_history_points",
    "outcome_data_quality_history_gap_count",
    "outcome_data_quality_last_update_age_ms",
    "outcome_data_quality_history_latest_age_ms",
    "completed_at_ms",
)

STATS_FIELDS = (
    "direction",
    "volume_bucket",
    "vwap_bucket",
    "oi_bucket",
    "oi_price_regime",
    "sample_size",
    "prob_pullback_or_bounce_1pct",
    "prob_pullback_or_bounce_2pct",
    "prob_pullback_or_bounce_3pct",
    "prob_pullback_or_bounce_5pct",
    "prob_continuation_1pct",
    "prob_continuation_2pct",
    "prob_continuation_3pct",
    "prob_continuation_5pct",
    "avg_return_30m",
    "avg_return_60m",
    "avg_return_120m",
    "median_return_30m",
    "median_return_60m",
    "median_return_120m",
    "avg_max_adverse_60m",
    "avg_max_favorable_60m",
    "bias",
    "confidence",
    "updated_at_ms",
)

LIQUIDATION_EVENT_FIELDS = (
    "symbol",
    "timestamp_ms",
    "direction",
    "event_price",
    "price_change_5m",
    "price_change_15m",
    "volume_ratio_60m",
    "long_liq_usd_5m",
    "short_liq_usd_5m",
    "total_liq_usd_5m",
    "liq_imbalance_ratio",
    "liq_event_count_5m",
    "bid_depth",
    "ask_depth",
    "depth_imbalance",
    "volume_depth_ratio",
    "open_interest",
    "open_interest_change_15m",
    "market_cap",
    "cmc_rank",
    "volume_24h",
    "percent_change_24h",
    "circulating_supply",
    "market_cap_bucket",
    "liq_size_bucket",
    "liq_imbalance_bucket",
    "price_move_bucket",
    "volume_bucket",
    "oi_bucket",
    "exhaustion_score",
    "exhaustion_state",
    "exhaustion_reasons",
    "relative_strength_value",
    "relative_strength_state",
    "status",
    "created_at_ms",
    "updated_at_ms",
)

LIQUIDATION_DECISION_FIELDS = (
    "event_id",
    "symbol",
    "timestamp_ms",
    "signal",
    "mode",
    "confidence",
    "edge_score",
    "entry_price",
    "expected_window",
    "sample_size",
    "stats_mode",
    "continuation_probability",
    "mean_reversion_probability",
    "median_return_60m",
    "avg_max_adverse_60m",
    "avg_max_favorable_60m",
    "edge_ratio",
    "expected_reward_risk",
    "exhaustion_score",
    "exhaustion_state",
    "relative_strength_value",
    "relative_strength_state",
    "reason",
    "risk_notes",
    "status",
    "created_at_ms",
    "updated_at_ms",
)

LIQUIDATION_DECISION_OUTCOME_FIELDS = (
    "decision_id",
    "event_id",
    "symbol",
    "signal",
    "window_minutes",
    "entry_price",
    "end_price",
    "price_return_pct",
    "return_pct",
    "mfe_pct",
    "mae_pct",
    "outcome_type",
    "completed_at_ms",
    "created_at_ms",
)

LIQUIDATION_DECISION_STATS_FIELDS = (
    "group_by",
    "group_value",
    "window_minutes",
    "sample_size",
    "win_count",
    "loss_count",
    "flat_count",
    "win_rate",
    "avg_return_pct",
    "median_return_pct",
    "avg_mfe_pct",
    "avg_mae_pct",
    "profit_factor",
    "avg_edge_score",
    "avg_expected_reward_risk",
    "updated_at_ms",
)

LIQUIDATION_OUTCOME_FIELDS = (
    "event_id",
    "symbol",
    "event_timestamp_ms",
    "price_after_5m",
    "price_after_15m",
    "price_after_30m",
    "price_after_60m",
    "price_after_120m",
    "future_return_5m",
    "future_return_15m",
    "future_return_30m",
    "future_return_60m",
    "future_return_120m",
    "max_favorable_5m",
    "max_favorable_15m",
    "max_favorable_30m",
    "max_favorable_60m",
    "max_favorable_120m",
    "max_adverse_5m",
    "max_adverse_15m",
    "max_adverse_30m",
    "max_adverse_60m",
    "max_adverse_120m",
    "mean_reversion_5m",
    "mean_reversion_15m",
    "mean_reversion_30m",
    "mean_reversion_60m",
    "mean_reversion_120m",
    "completed_at_ms",
)

LIQUIDATION_STATS_FIELDS = (
    "direction",
    "liq_size_bucket",
    "liq_imbalance_bucket",
    "price_move_bucket",
    "volume_bucket",
    "oi_bucket",
    "market_cap_bucket",
    "stats_mode",
    "sample_size",
    "continuation_count",
    "mean_reversion_count",
    "continuation_probability",
    "mean_reversion_probability",
    "prob_mean_reversion_1pct",
    "prob_mean_reversion_2pct",
    "prob_mean_reversion_3pct",
    "prob_continuation_1pct",
    "prob_continuation_2pct",
    "prob_continuation_3pct",
    "avg_return_15m",
    "avg_return_60m",
    "median_return_15m",
    "median_return_60m",
    "avg_max_adverse_60m",
    "avg_max_favorable_60m",
    "bias",
    "confidence",
    "updated_at_ms",
)

RAW_LIQUIDATION_PRINT_FIELDS = (
    "symbol",
    "ts_ms",
    "position_side",
    "direction",
    "price",
    "qty",
    "usd_notional",
    "source",
    "created_at_ms",
)

LIQUIDATION_BURST_FIELDS = (
    "symbol",
    "direction",
    "position_side",
    "burst_start_ts_ms",
    "burst_end_ts_ms",
    "duration_ms",
    "event_count",
    "total_liq_usd",
    "max_single_liq_usd",
    "vwap_liq_price",
    "price_at_start",
    "price_at_end",
    "price_change_during_burst_pct",
    "event_price",
    "source",
    "is_correlated_child",
    "parent_burst_id",
    "decision",
    "confidence",
    "decision_basis",
    "decision_reason",
    "sample_size",
    "status",
    "created_at_ms",
    "updated_at_ms",
)

LIQUIDATION_BURST_OUTCOME_FIELDS = (
    "burst_id",
    "symbol",
    "window_minutes",
    "entry_price",
    "end_price",
    "return_pct",
    "mfe_pct",
    "mae_pct",
    "time_to_peak_ms",
    "time_to_trough_ms",
    "efficiency_ratio",
    "outcome_type",
    "completed_at_ms",
    "created_at_ms",
)

LIQUIDATION_BURST_STATS_FIELDS = (
    "direction",
    "window_minutes",
    "similarity_basis",
    "sample_size",
    "win_rate",
    "continuation_probability",
    "mean_reversion_probability",
    "neutral_probability",
    "avg_return_pct",
    "median_return_pct",
    "std_return_pct",
    "avg_mfe_pct",
    "avg_mae_pct",
    "edge_ratio",
    "profit_factor",
    "created_at_ms",
)

BTC_IMPULSE_EVENT_FIELDS = (
    "timestamp_ms",
    "btc_window",
    "window_minutes",
    "btc_change_pct",
    "btc_price",
    "market_regime",
    "data_quality_is_usable",
    "data_quality_skip_reasons",
    "data_quality_snapshot",
    "data_quality_history_points",
    "data_quality_history_gap_count",
    "data_quality_last_update_age_ms",
    "data_quality_history_latest_age_ms",
    "status",
    "created_at_ms",
    "updated_at_ms",
)

BTC_IMPULSE_ALT_OUTCOME_FIELDS = (
    "impulse_event_id",
    "symbol",
    "event_timestamp_ms",
    "entry_price",
    "entry_alt_change_pct",
    "entry_excess_return_pct",
    "volume_ratio",
    "return_5m",
    "return_15m",
    "return_30m",
    "return_60m",
    "max_favorable_move",
    "max_adverse_move",
    "data_quality_is_usable",
    "data_quality_skip_reasons",
    "data_quality_snapshot",
    "status",
    "created_at_ms",
    "updated_at_ms",
)

BTC_IMPULSE_BASKET_FIELDS = (
    "impulse_event_id",
    "strategy_name",
    "basket_candidates",
    "basket_weights",
    "basket_return_5m",
    "basket_return_15m",
    "basket_return_30m",
    "basket_return_60m",
    "basket_max_drawdown",
    "basket_take_profit_hit",
    "basket_stop_hit",
    "status",
    "created_at_ms",
    "updated_at_ms",
)


class EventStore:
    def __init__(self, db_path: str = EVENT_DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def initialize(self) -> None:
        with self.connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    timestamp_ms REAL NOT NULL,
                    direction TEXT NOT NULL,
                    current_price REAL NOT NULL,
                    price_change_5m REAL,
                    price_change_15m REAL,
                    price_change_30m REAL,
                    volume_ratio_60m REAL,
                    vwap_60m REAL,
                    vwap_120m REAL,
                    vwap_distance_60m_pct REAL,
                    vwap_distance_120m_pct REAL,
                    atr_15m_pct REAL,
                    impulse_atr_15m REAL,
                    open_interest REAL,
                    open_interest_change_5m REAL,
                    open_interest_change_15m REAL,
                    open_interest_change_30m REAL,
                    volume_bucket TEXT,
                    vwap_bucket TEXT,
                    oi_bucket TEXT,
                    oi_price_regime TEXT,
                    data_quality_is_usable INTEGER,
                    data_quality_skip_reasons TEXT,
                    data_quality_snapshot TEXT,
                    data_quality_history_points INTEGER,
                    data_quality_history_gap_count INTEGER,
                    data_quality_last_update_age_ms REAL,
                    data_quality_history_latest_age_ms REAL,
                    status TEXT NOT NULL DEFAULT 'PENDING',
                    created_at_ms REAL NOT NULL,
                    updated_at_ms REAL NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_events_symbol_time
                    ON events(symbol, timestamp_ms);
                CREATE INDEX IF NOT EXISTS idx_events_status_time
                    ON events(status, timestamp_ms);
                CREATE INDEX IF NOT EXISTS idx_events_group
                    ON events(direction, volume_bucket, vwap_bucket, oi_bucket, oi_price_regime);

                CREATE TABLE IF NOT EXISTS event_outcomes (
                    event_id INTEGER PRIMARY KEY,
                    symbol TEXT NOT NULL,
                    event_timestamp_ms REAL NOT NULL,
                    future_return_5m REAL,
                    future_return_15m REAL,
                    future_return_30m REAL,
                    future_return_60m REAL,
                    future_return_120m REAL,
                    max_favorable_5m REAL,
                    max_favorable_15m REAL,
                    max_favorable_30m REAL,
                    max_favorable_60m REAL,
                    max_favorable_120m REAL,
                    max_adverse_5m REAL,
                    max_adverse_15m REAL,
                    max_adverse_30m REAL,
                    max_adverse_60m REAL,
                    max_adverse_120m REAL,
                    pullback_or_bounce_5m REAL,
                    pullback_or_bounce_15m REAL,
                    pullback_or_bounce_30m REAL,
                    pullback_or_bounce_60m REAL,
                    pullback_or_bounce_120m REAL,
                    outcome_data_quality_is_usable INTEGER,
                    outcome_data_quality_skip_reasons TEXT,
                    outcome_data_quality_snapshot TEXT,
                    outcome_data_quality_history_points INTEGER,
                    outcome_data_quality_history_gap_count INTEGER,
                    outcome_data_quality_last_update_age_ms REAL,
                    outcome_data_quality_history_latest_age_ms REAL,
                    completed_at_ms REAL,
                    FOREIGN KEY(event_id) REFERENCES events(id)
                );

                CREATE TABLE IF NOT EXISTS event_stats_cache (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    direction TEXT NOT NULL,
                    volume_bucket TEXT NOT NULL,
                    vwap_bucket TEXT NOT NULL,
                    oi_bucket TEXT NOT NULL,
                    oi_price_regime TEXT NOT NULL,
                    sample_size INTEGER NOT NULL,
                    prob_pullback_or_bounce_1pct REAL NOT NULL,
                    prob_pullback_or_bounce_2pct REAL NOT NULL,
                    prob_pullback_or_bounce_3pct REAL NOT NULL,
                    prob_pullback_or_bounce_5pct REAL NOT NULL,
                    prob_continuation_1pct REAL NOT NULL,
                    prob_continuation_2pct REAL NOT NULL,
                    prob_continuation_3pct REAL NOT NULL,
                    prob_continuation_5pct REAL NOT NULL,
                    avg_return_30m REAL NOT NULL,
                    avg_return_60m REAL NOT NULL,
                    avg_return_120m REAL NOT NULL,
                    median_return_30m REAL NOT NULL,
                    median_return_60m REAL NOT NULL,
                    median_return_120m REAL NOT NULL,
                    avg_max_adverse_60m REAL NOT NULL,
                    avg_max_favorable_60m REAL NOT NULL,
                    bias TEXT NOT NULL,
                    confidence TEXT NOT NULL,
                    updated_at_ms REAL NOT NULL,
                    UNIQUE(direction, volume_bucket, vwap_bucket, oi_bucket, oi_price_regime)
                );

                CREATE TABLE IF NOT EXISTS liquidation_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    timestamp_ms REAL NOT NULL,
                    direction TEXT NOT NULL,
                    event_price REAL NOT NULL,
                    price_change_5m REAL,
                    price_change_15m REAL,
                    volume_ratio_60m REAL,
                    long_liq_usd_5m REAL,
                    short_liq_usd_5m REAL,
                    total_liq_usd_5m REAL,
                    liq_imbalance_ratio REAL,
                    liq_event_count_5m INTEGER,
                    bid_depth REAL,
                    ask_depth REAL,
                    depth_imbalance REAL,
                    volume_depth_ratio REAL,
                    open_interest REAL,
                    open_interest_change_15m REAL,
                    market_cap REAL,
                    cmc_rank INTEGER,
                    volume_24h REAL,
                    percent_change_24h REAL,
                    circulating_supply REAL,
                    market_cap_bucket TEXT,
                    liq_size_bucket TEXT,
                    liq_imbalance_bucket TEXT,
                    price_move_bucket TEXT,
                    volume_bucket TEXT,
                    oi_bucket TEXT,
                    status TEXT NOT NULL DEFAULT 'PENDING',
                    created_at_ms REAL NOT NULL,
                    updated_at_ms REAL NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_liq_events_symbol_time
                    ON liquidation_events(symbol, timestamp_ms);
                CREATE INDEX IF NOT EXISTS idx_liq_events_status_time
                    ON liquidation_events(status, timestamp_ms);
                CREATE INDEX IF NOT EXISTS idx_liq_events_group
                    ON liquidation_events(direction, liq_size_bucket, liq_imbalance_bucket, price_move_bucket, volume_bucket, oi_bucket);

                CREATE TABLE IF NOT EXISTS liquidation_event_outcomes (
                    event_id INTEGER PRIMARY KEY,
                    symbol TEXT NOT NULL,
                    event_timestamp_ms REAL NOT NULL,
                    price_after_5m REAL,
                    price_after_15m REAL,
                    price_after_30m REAL,
                    price_after_60m REAL,
                    price_after_120m REAL,
                    future_return_5m REAL,
                    future_return_15m REAL,
                    future_return_30m REAL,
                    future_return_60m REAL,
                    future_return_120m REAL,
                    max_favorable_5m REAL,
                    max_favorable_15m REAL,
                    max_favorable_30m REAL,
                    max_favorable_60m REAL,
                    max_favorable_120m REAL,
                    max_adverse_5m REAL,
                    max_adverse_15m REAL,
                    max_adverse_30m REAL,
                    max_adverse_60m REAL,
                    max_adverse_120m REAL,
                    mean_reversion_5m REAL,
                    mean_reversion_15m REAL,
                    mean_reversion_30m REAL,
                    mean_reversion_60m REAL,
                    mean_reversion_120m REAL,
                    completed_at_ms REAL,
                    FOREIGN KEY(event_id) REFERENCES liquidation_events(id)
                );

                CREATE TABLE IF NOT EXISTS liquidation_event_stats_cache (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    direction TEXT NOT NULL,
                    liq_size_bucket TEXT NOT NULL,
                    liq_imbalance_bucket TEXT NOT NULL,
                    price_move_bucket TEXT NOT NULL,
                    volume_bucket TEXT NOT NULL,
                    oi_bucket TEXT NOT NULL,
                    market_cap_bucket TEXT NOT NULL DEFAULT 'unknown',
                    stats_mode TEXT NOT NULL DEFAULT 'broad',
                    sample_size INTEGER NOT NULL,
                    continuation_count INTEGER NOT NULL DEFAULT 0,
                    mean_reversion_count INTEGER NOT NULL DEFAULT 0,
                    continuation_probability REAL NOT NULL DEFAULT 0,
                    mean_reversion_probability REAL NOT NULL DEFAULT 0,
                    prob_mean_reversion_1pct REAL NOT NULL,
                    prob_mean_reversion_2pct REAL NOT NULL,
                    prob_mean_reversion_3pct REAL NOT NULL,
                    prob_continuation_1pct REAL NOT NULL,
                    prob_continuation_2pct REAL NOT NULL,
                    prob_continuation_3pct REAL NOT NULL,
                    avg_return_15m REAL NOT NULL,
                    avg_return_60m REAL NOT NULL,
                    median_return_15m REAL NOT NULL DEFAULT 0,
                    median_return_60m REAL NOT NULL DEFAULT 0,
                    avg_max_adverse_60m REAL NOT NULL,
                    avg_max_favorable_60m REAL NOT NULL,
                    bias TEXT NOT NULL,
                    confidence TEXT NOT NULL,
                    updated_at_ms REAL NOT NULL,
                    UNIQUE(direction, liq_size_bucket, liq_imbalance_bucket, price_move_bucket, volume_bucket, oi_bucket)
                );

                CREATE TABLE IF NOT EXISTS raw_liquidation_prints (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    ts_ms REAL NOT NULL,
                    position_side TEXT,
                    direction TEXT NOT NULL,
                    price REAL NOT NULL,
                    qty REAL,
                    usd_notional REAL NOT NULL,
                    source TEXT NOT NULL DEFAULT 'live',
                    created_at_ms REAL NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_raw_liq_prints_symbol_direction_time
                    ON raw_liquidation_prints(symbol, direction, ts_ms);

                CREATE TABLE IF NOT EXISTS liquidation_bursts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    position_side TEXT,
                    burst_start_ts_ms REAL NOT NULL,
                    burst_end_ts_ms REAL NOT NULL,
                    duration_ms REAL NOT NULL,
                    event_count INTEGER NOT NULL,
                    total_liq_usd REAL NOT NULL,
                    max_single_liq_usd REAL NOT NULL,
                    vwap_liq_price REAL,
                    price_at_start REAL,
                    price_at_end REAL,
                    price_change_during_burst_pct REAL,
                    event_price REAL,
                    source TEXT NOT NULL DEFAULT 'live',
                    is_correlated_child INTEGER NOT NULL DEFAULT 0,
                    parent_burst_id INTEGER,
                    decision TEXT,
                    confidence TEXT,
                    decision_basis TEXT,
                    decision_reason TEXT,
                    sample_size INTEGER,
                    status TEXT NOT NULL DEFAULT 'PENDING',
                    created_at_ms REAL NOT NULL,
                    updated_at_ms REAL NOT NULL,
                    FOREIGN KEY(parent_burst_id) REFERENCES liquidation_bursts(id)
                );

                CREATE INDEX IF NOT EXISTS idx_liq_bursts_symbol_direction_time
                    ON liquidation_bursts(symbol, direction, burst_start_ts_ms);
                CREATE INDEX IF NOT EXISTS idx_liq_bursts_status_time
                    ON liquidation_bursts(status, burst_start_ts_ms);
                CREATE INDEX IF NOT EXISTS idx_liq_bursts_correlated
                    ON liquidation_bursts(is_correlated_child, direction);

                CREATE TABLE IF NOT EXISTS liquidation_burst_outcomes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    burst_id INTEGER NOT NULL,
                    symbol TEXT NOT NULL,
                    window_minutes INTEGER NOT NULL,
                    entry_price REAL NOT NULL,
                    end_price REAL,
                    return_pct REAL,
                    mfe_pct REAL,
                    mae_pct REAL,
                    time_to_peak_ms REAL,
                    time_to_trough_ms REAL,
                    efficiency_ratio REAL,
                    outcome_type TEXT,
                    completed_at_ms REAL,
                    created_at_ms REAL NOT NULL,
                    UNIQUE(burst_id, window_minutes),
                    FOREIGN KEY(burst_id) REFERENCES liquidation_bursts(id)
                );

                CREATE INDEX IF NOT EXISTS idx_liq_burst_outcomes_window
                    ON liquidation_burst_outcomes(window_minutes, outcome_type);

                CREATE TABLE IF NOT EXISTS liquidation_burst_stats (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    direction TEXT NOT NULL,
                    window_minutes INTEGER NOT NULL,
                    similarity_basis TEXT NOT NULL,
                    sample_size INTEGER NOT NULL,
                    win_rate REAL NOT NULL,
                    continuation_probability REAL NOT NULL,
                    mean_reversion_probability REAL NOT NULL,
                    neutral_probability REAL NOT NULL,
                    avg_return_pct REAL NOT NULL,
                    median_return_pct REAL NOT NULL,
                    std_return_pct REAL NOT NULL,
                    avg_mfe_pct REAL NOT NULL,
                    avg_mae_pct REAL NOT NULL,
                    edge_ratio REAL NOT NULL,
                    profit_factor REAL NOT NULL,
                    created_at_ms REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS liquidation_decisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id INTEGER NOT NULL,
                    symbol TEXT NOT NULL,
                    timestamp_ms REAL NOT NULL,
                    signal TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    confidence TEXT NOT NULL,
                    edge_score REAL,
                    entry_price REAL,
                    expected_window TEXT,
                    sample_size INTEGER,
                    stats_mode TEXT,
                    continuation_probability REAL,
                    mean_reversion_probability REAL,
                    median_return_60m REAL,
                    avg_max_adverse_60m REAL,
                    avg_max_favorable_60m REAL,
                    edge_ratio REAL,
                    expected_reward_risk REAL,
                    exhaustion_score REAL,
                    exhaustion_state TEXT,
                    relative_strength_value REAL,
                    relative_strength_state TEXT,
                    reason TEXT,
                    risk_notes TEXT,
                    status TEXT NOT NULL DEFAULT 'PENDING',
                    created_at_ms REAL NOT NULL,
                    updated_at_ms REAL NOT NULL,
                    FOREIGN KEY(event_id) REFERENCES liquidation_events(id)
                );

                CREATE INDEX IF NOT EXISTS idx_liq_decisions_event
                    ON liquidation_decisions(event_id);
                CREATE INDEX IF NOT EXISTS idx_liq_decisions_symbol_time
                    ON liquidation_decisions(symbol, timestamp_ms);

                CREATE TABLE IF NOT EXISTS liquidation_decision_outcomes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    decision_id INTEGER NOT NULL,
                    event_id INTEGER NOT NULL,
                    symbol TEXT NOT NULL,
                    signal TEXT NOT NULL,
                    window_minutes INTEGER NOT NULL,
                    entry_price REAL NOT NULL,
                    end_price REAL NOT NULL,
                    price_return_pct REAL NOT NULL,
                    return_pct REAL NOT NULL,
                    mfe_pct REAL NOT NULL,
                    mae_pct REAL NOT NULL,
                    outcome_type TEXT NOT NULL,
                    completed_at_ms REAL,
                    created_at_ms REAL NOT NULL,
                    UNIQUE(decision_id, window_minutes),
                    FOREIGN KEY(decision_id) REFERENCES liquidation_decisions(id),
                    FOREIGN KEY(event_id) REFERENCES liquidation_events(id)
                );

                CREATE INDEX IF NOT EXISTS idx_liq_decision_outcomes_decision
                    ON liquidation_decision_outcomes(decision_id);
                CREATE INDEX IF NOT EXISTS idx_liq_decision_outcomes_window
                    ON liquidation_decision_outcomes(window_minutes, outcome_type);

                CREATE TABLE IF NOT EXISTS liquidation_decision_stats (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    group_by TEXT NOT NULL,
                    group_value TEXT NOT NULL,
                    window_minutes INTEGER NOT NULL,
                    sample_size INTEGER NOT NULL,
                    win_count INTEGER NOT NULL,
                    loss_count INTEGER NOT NULL,
                    flat_count INTEGER NOT NULL,
                    win_rate REAL NOT NULL,
                    avg_return_pct REAL NOT NULL,
                    median_return_pct REAL NOT NULL,
                    avg_mfe_pct REAL NOT NULL,
                    avg_mae_pct REAL NOT NULL,
                    profit_factor REAL NOT NULL,
                    avg_edge_score REAL NOT NULL,
                    avg_expected_reward_risk REAL NOT NULL,
                    updated_at_ms REAL NOT NULL,
                    UNIQUE(group_by, group_value, window_minutes)
                );

                CREATE TABLE IF NOT EXISTS btc_impulse_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp_ms REAL NOT NULL,
                    btc_window TEXT NOT NULL,
                    window_minutes INTEGER NOT NULL,
                    btc_change_pct REAL NOT NULL,
                    btc_price REAL NOT NULL,
                    market_regime TEXT NOT NULL,
                    data_quality_is_usable INTEGER,
                    data_quality_skip_reasons TEXT,
                    data_quality_snapshot TEXT,
                    data_quality_history_points INTEGER,
                    data_quality_history_gap_count INTEGER,
                    data_quality_last_update_age_ms REAL,
                    data_quality_history_latest_age_ms REAL,
                    status TEXT NOT NULL DEFAULT 'PENDING',
                    created_at_ms REAL NOT NULL,
                    updated_at_ms REAL NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_btc_impulse_events_window_time
                    ON btc_impulse_events(btc_window, timestamp_ms);
                CREATE INDEX IF NOT EXISTS idx_btc_impulse_events_status_time
                    ON btc_impulse_events(status, timestamp_ms);

                CREATE TABLE IF NOT EXISTS btc_impulse_alt_outcomes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    impulse_event_id INTEGER NOT NULL,
                    symbol TEXT NOT NULL,
                    event_timestamp_ms REAL NOT NULL,
                    entry_price REAL NOT NULL,
                    entry_alt_change_pct REAL,
                    entry_excess_return_pct REAL,
                    volume_ratio REAL,
                    return_5m REAL,
                    return_15m REAL,
                    return_30m REAL,
                    return_60m REAL,
                    max_favorable_move REAL,
                    max_adverse_move REAL,
                    data_quality_is_usable INTEGER,
                    data_quality_skip_reasons TEXT,
                    data_quality_snapshot TEXT,
                    status TEXT NOT NULL DEFAULT 'PENDING',
                    created_at_ms REAL NOT NULL,
                    updated_at_ms REAL NOT NULL,
                    UNIQUE(impulse_event_id, symbol),
                    FOREIGN KEY(impulse_event_id) REFERENCES btc_impulse_events(id)
                );

                CREATE INDEX IF NOT EXISTS idx_btc_impulse_alt_symbol
                    ON btc_impulse_alt_outcomes(symbol, event_timestamp_ms);
                CREATE INDEX IF NOT EXISTS idx_btc_impulse_alt_event
                    ON btc_impulse_alt_outcomes(impulse_event_id, status);

                CREATE TABLE IF NOT EXISTS btc_impulse_baskets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    impulse_event_id INTEGER NOT NULL,
                    strategy_name TEXT NOT NULL,
                    basket_candidates TEXT NOT NULL,
                    basket_weights TEXT NOT NULL,
                    basket_return_5m REAL,
                    basket_return_15m REAL,
                    basket_return_30m REAL,
                    basket_return_60m REAL,
                    basket_max_drawdown REAL,
                    basket_take_profit_hit INTEGER,
                    basket_stop_hit INTEGER,
                    status TEXT NOT NULL DEFAULT 'PENDING',
                    created_at_ms REAL NOT NULL,
                    updated_at_ms REAL NOT NULL,
                    UNIQUE(impulse_event_id, strategy_name),
                    FOREIGN KEY(impulse_event_id) REFERENCES btc_impulse_events(id)
                );
                """)
            self.ensure_columns(
                conn,
                "events",
                {
                    "data_quality_is_usable": "INTEGER",
                    "data_quality_skip_reasons": "TEXT",
                    "data_quality_snapshot": "TEXT",
                    "data_quality_history_points": "INTEGER",
                    "data_quality_history_gap_count": "INTEGER",
                    "data_quality_last_update_age_ms": "REAL",
                    "data_quality_history_latest_age_ms": "REAL",
                },
            )
            self.ensure_columns(
                conn,
                "event_outcomes",
                {
                    "outcome_data_quality_is_usable": "INTEGER",
                    "outcome_data_quality_skip_reasons": "TEXT",
                    "outcome_data_quality_snapshot": "TEXT",
                    "outcome_data_quality_history_points": "INTEGER",
                    "outcome_data_quality_history_gap_count": "INTEGER",
                    "outcome_data_quality_last_update_age_ms": "REAL",
                    "outcome_data_quality_history_latest_age_ms": "REAL",
                },
            )
            self.ensure_columns(
                conn,
                "liquidation_events",
                {
                    "market_cap": "REAL",
                    "cmc_rank": "INTEGER",
                    "volume_24h": "REAL",
                    "percent_change_24h": "REAL",
                    "circulating_supply": "REAL",
                    "market_cap_bucket": "TEXT",
                    "exhaustion_score": "REAL",
                    "exhaustion_state": "TEXT",
                    "exhaustion_reasons": "TEXT",
                    "relative_strength_value": "REAL",
                    "relative_strength_state": "TEXT",
                },
            )
            self.ensure_columns(
                conn,
                "liquidation_event_outcomes",
                {
                    "price_after_5m": "REAL",
                    "price_after_15m": "REAL",
                    "price_after_30m": "REAL",
                    "price_after_60m": "REAL",
                    "price_after_120m": "REAL",
                },
            )
            self.ensure_columns(
                conn,
                "liquidation_event_stats_cache",
                {
                    "market_cap_bucket": "TEXT NOT NULL DEFAULT 'unknown'",
                    "stats_mode": "TEXT NOT NULL DEFAULT 'broad'",
                    "continuation_count": "INTEGER NOT NULL DEFAULT 0",
                    "mean_reversion_count": "INTEGER NOT NULL DEFAULT 0",
                    "continuation_probability": "REAL NOT NULL DEFAULT 0",
                    "mean_reversion_probability": "REAL NOT NULL DEFAULT 0",
                    "median_return_15m": "REAL NOT NULL DEFAULT 0",
                    "median_return_60m": "REAL NOT NULL DEFAULT 0",
                },
            )
            self.ensure_columns(
                conn,
                "liquidation_decisions",
                {
                    "status": "TEXT NOT NULL DEFAULT 'PENDING'",
                    "updated_at_ms": "REAL NOT NULL DEFAULT 0",
                },
            )
            self.ensure_columns(
                conn,
                "btc_impulse_events",
                {
                    "data_quality_is_usable": "INTEGER",
                    "data_quality_skip_reasons": "TEXT",
                    "data_quality_snapshot": "TEXT",
                    "data_quality_history_points": "INTEGER",
                    "data_quality_history_gap_count": "INTEGER",
                    "data_quality_last_update_age_ms": "REAL",
                    "data_quality_history_latest_age_ms": "REAL",
                },
            )
        logger.info(f"Event store initialized at {self.db_path}")

    @staticmethod
    def row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        return dict(row)

    @staticmethod
    def ensure_columns(
        conn: sqlite3.Connection, table: str, columns: Dict[str, str]
    ) -> None:
        existing = {
            row["name"]
            for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
        for name, definition in columns.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")

    def insert_event(self, event: Dict[str, Any]) -> int:
        now_ms = time.time() * 1000
        payload = dict(event)
        payload.setdefault("status", "PENDING")
        payload.setdefault("created_at_ms", now_ms)
        payload.setdefault("updated_at_ms", now_ms)
        fields = [field for field in EVENT_FIELDS if field in payload]
        placeholders = ", ".join("?" for _ in fields)
        sql = f"INSERT INTO events ({', '.join(fields)}) VALUES ({placeholders})"
        with self.connect() as conn:
            cur = conn.execute(sql, [payload[field] for field in fields])
            return int(cur.lastrowid)

    def insert_btc_impulse_event(self, event: Dict[str, Any]) -> int:
        now_ms = time.time() * 1000
        payload = dict(event)
        payload.setdefault("status", "PENDING")
        payload.setdefault("created_at_ms", now_ms)
        payload.setdefault("updated_at_ms", now_ms)
        fields = [field for field in BTC_IMPULSE_EVENT_FIELDS if field in payload]
        placeholders = ", ".join("?" for _ in fields)
        sql = (
            f"INSERT INTO btc_impulse_events ({', '.join(fields)}) "
            f"VALUES ({placeholders})"
        )
        with self.connect() as conn:
            cur = conn.execute(sql, [payload[field] for field in fields])
            return int(cur.lastrowid)

    def has_recent_btc_impulse_event(
        self, btc_window: str, since_ms: float, statuses: Iterable[str]
    ) -> bool:
        placeholders = ", ".join("?" for _ in statuses)
        sql = f"""
            SELECT 1 FROM btc_impulse_events
            WHERE btc_window = ? AND timestamp_ms >= ?
              AND status IN ({placeholders})
            LIMIT 1
        """
        with self.connect() as conn:
            row = conn.execute(sql, [btc_window, since_ms, *statuses]).fetchone()
            return row is not None

    def upsert_btc_impulse_alt_outcome(self, outcome: Dict[str, Any]) -> None:
        now_ms = time.time() * 1000
        payload = dict(outcome)
        payload.setdefault("status", "PENDING")
        payload.setdefault("created_at_ms", now_ms)
        payload.setdefault("updated_at_ms", now_ms)
        fields = [field for field in BTC_IMPULSE_ALT_OUTCOME_FIELDS if field in payload]
        update_fields = [
            field
            for field in fields
            if field not in {"impulse_event_id", "symbol", "created_at_ms"}
        ]
        sql = f"""
            INSERT INTO btc_impulse_alt_outcomes ({', '.join(fields)})
            VALUES ({', '.join('?' for _ in fields)})
            ON CONFLICT(impulse_event_id, symbol) DO UPDATE SET
            {', '.join(f'{field}=excluded.{field}' for field in update_fields)}
        """
        with self.connect() as conn:
            conn.execute(sql, [payload[field] for field in fields])

    def upsert_btc_impulse_basket(self, basket: Dict[str, Any]) -> None:
        now_ms = time.time() * 1000
        payload = dict(basket)
        payload.setdefault("strategy_name", "equal_weight_excess")
        payload.setdefault("status", "PENDING")
        payload.setdefault("created_at_ms", now_ms)
        payload.setdefault("updated_at_ms", now_ms)
        fields = [field for field in BTC_IMPULSE_BASKET_FIELDS if field in payload]
        update_fields = [
            field
            for field in fields
            if field not in {"impulse_event_id", "strategy_name", "created_at_ms"}
        ]
        sql = f"""
            INSERT INTO btc_impulse_baskets ({', '.join(fields)})
            VALUES ({', '.join('?' for _ in fields)})
            ON CONFLICT(impulse_event_id, strategy_name) DO UPDATE SET
            {', '.join(f'{field}=excluded.{field}' for field in update_fields)}
        """
        with self.connect() as conn:
            conn.execute(sql, [payload[field] for field in fields])

    def get_pending_btc_impulse_events(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM btc_impulse_events
                WHERE status = 'PENDING'
                ORDER BY timestamp_ms ASC
                LIMIT ?
                """,
                [limit],
            ).fetchall()
            return [self.row_to_dict(row) for row in rows]

    def get_btc_impulse_alt_outcomes(
        self, impulse_event_id: int
    ) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM btc_impulse_alt_outcomes
                WHERE impulse_event_id = ?
                ORDER BY entry_excess_return_pct DESC
                """,
                [impulse_event_id],
            ).fetchall()
            return [self.row_to_dict(row) for row in rows]

    def get_btc_impulse_baskets(self, impulse_event_id: int) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM btc_impulse_baskets
                WHERE impulse_event_id = ?
                ORDER BY strategy_name
                """,
                [impulse_event_id],
            ).fetchall()
            return [self.row_to_dict(row) for row in rows]

    def update_btc_impulse_event_status(self, event_id: int, status: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE btc_impulse_events
                SET status = ?, updated_at_ms = ?
                WHERE id = ?
                """,
                [status, time.time() * 1000, event_id],
            )

    def get_recent_btc_impulse_events(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM btc_impulse_events
                ORDER BY timestamp_ms DESC
                LIMIT ?
                """,
                [limit],
            ).fetchall()
            events = [self.row_to_dict(row) for row in rows]

        for event in events:
            event["alt_outcomes"] = self.get_btc_impulse_alt_outcomes(event["id"])
            event["baskets"] = self.get_btc_impulse_baskets(event["id"])
        return events

    def has_recent_event(
        self, symbol: str, direction: str, since_ms: float, statuses: Iterable[str]
    ) -> bool:
        placeholders = ", ".join("?" for _ in statuses)
        sql = f"""
            SELECT 1 FROM events
            WHERE symbol = ? AND direction = ? AND timestamp_ms >= ?
              AND status IN ({placeholders})
            LIMIT 1
        """
        with self.connect() as conn:
            row = conn.execute(sql, [symbol, direction, since_ms, *statuses]).fetchone()
            return row is not None

    def get_pending_events(self, limit: int = 500) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM events
                WHERE status = 'PENDING'
                ORDER BY timestamp_ms ASC
                LIMIT ?
                """,
                [limit],
            ).fetchall()
            return [self.row_to_dict(row) for row in rows]

    def upsert_outcome(self, event_id: int, outcome: Dict[str, Any]) -> None:
        payload = {field: outcome.get(field) for field in OUTCOME_FIELDS}
        payload["event_id"] = event_id
        fields = list(payload.keys())
        update_fields = [field for field in fields if field != "event_id"]
        sql = f"""
            INSERT INTO event_outcomes ({', '.join(fields)})
            VALUES ({', '.join('?' for _ in fields)})
            ON CONFLICT(event_id) DO UPDATE SET
            {', '.join(f'{field}=excluded.{field}' for field in update_fields)}
        """
        with self.connect() as conn:
            conn.execute(sql, [payload[field] for field in fields])

    def update_event_status(self, event_id: int, status: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE events SET status = ?, updated_at_ms = ? WHERE id = ?",
                [status, time.time() * 1000, event_id],
            )

    def get_recent_events(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT e.*,
                       o.future_return_5m, o.future_return_15m,
                       o.future_return_30m, o.future_return_60m,
                       o.max_favorable_5m, o.max_favorable_15m,
                       o.max_favorable_30m, o.max_favorable_60m,
                       o.max_adverse_5m, o.max_adverse_15m,
                       o.max_adverse_30m, o.max_adverse_60m,
                       o.pullback_or_bounce_5m, o.pullback_or_bounce_15m,
                       o.pullback_or_bounce_30m, o.pullback_or_bounce_60m,
                       o.outcome_data_quality_is_usable,
                       o.outcome_data_quality_skip_reasons,
                       o.outcome_data_quality_snapshot,
                       o.outcome_data_quality_history_points,
                       o.outcome_data_quality_history_gap_count,
                       o.outcome_data_quality_last_update_age_ms,
                       o.outcome_data_quality_history_latest_age_ms
                FROM events e
                LEFT JOIN event_outcomes o ON o.event_id = e.id
                ORDER BY e.timestamp_ms DESC
                LIMIT ?
                """,
                [limit],
            ).fetchall()
            return [self.row_to_dict(row) for row in rows]

    def replace_stats(self, stats: List[Dict[str, Any]]) -> None:
        fields = list(STATS_FIELDS)
        update_fields = [
            field
            for field in fields
            if field
            not in {
                "direction",
                "volume_bucket",
                "vwap_bucket",
                "oi_bucket",
                "oi_price_regime",
            }
        ]
        sql = f"""
            INSERT INTO event_stats_cache ({', '.join(fields)})
            VALUES ({', '.join('?' for _ in fields)})
            ON CONFLICT(direction, volume_bucket, vwap_bucket, oi_bucket, oi_price_regime)
            DO UPDATE SET {', '.join(f'{field}=excluded.{field}' for field in update_fields)}
        """
        with self.connect() as conn:
            for stat in stats:
                conn.execute(sql, [stat.get(field) for field in fields])

    def get_stats(self, limit: int = 500) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM event_stats_cache
                ORDER BY sample_size DESC, prob_pullback_or_bounce_3pct DESC
                LIMIT ?
                """,
                [limit],
            ).fetchall()
            return [self.row_to_dict(row) for row in rows]

    def get_matching_stats(self, event: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM event_stats_cache
                WHERE direction = ?
                  AND volume_bucket = ?
                  AND vwap_bucket = ?
                  AND oi_bucket = ?
                  AND oi_price_regime = ?
                """,
                [
                    event.get("direction"),
                    event.get("volume_bucket"),
                    event.get("vwap_bucket"),
                    event.get("oi_bucket"),
                    event.get("oi_price_regime"),
                ],
            ).fetchone()
            return self.row_to_dict(row) if row else None

    def export_json(self, rows: List[Dict[str, Any]]) -> str:
        return json.dumps(rows, ensure_ascii=False)

    def insert_liquidation_event(self, event: Dict[str, Any]) -> int:
        now_ms = time.time() * 1000
        payload = dict(event)
        payload.setdefault("status", "PENDING")
        payload.setdefault("created_at_ms", now_ms)
        payload.setdefault("updated_at_ms", now_ms)
        fields = [field for field in LIQUIDATION_EVENT_FIELDS if field in payload]
        placeholders = ", ".join("?" for _ in fields)
        sql = f"INSERT INTO liquidation_events ({', '.join(fields)}) VALUES ({placeholders})"
        with self.connect() as conn:
            cur = conn.execute(sql, [payload[field] for field in fields])
            return int(cur.lastrowid)

    def insert_liquidation_decision(
        self, event: Dict[str, Any], decision: Dict[str, Any]
    ) -> int:
        now_ms = time.time() * 1000
        risk_notes = decision.get("risk_notes") or decision.get("warnings") or []
        payload = {
            "event_id": event.get("id"),
            "symbol": event.get("symbol"),
            "timestamp_ms": event.get("timestamp_ms") or now_ms,
            "signal": decision.get("signal", "WATCH"),
            "mode": decision.get("mode") or decision.get("bias") or "NO_EDGE",
            "confidence": decision.get("confidence", "LOW"),
            "edge_score": decision.get("edge_score"),
            "entry_price": decision.get("entry_price") or event.get("event_price"),
            "expected_window": decision.get("expected_window"),
            "sample_size": decision.get("sample_size"),
            "stats_mode": decision.get("stats_mode"),
            "continuation_probability": decision.get("continuation_probability"),
            "mean_reversion_probability": decision.get("mean_reversion_probability"),
            "median_return_60m": decision.get("median_return_60m"),
            "avg_max_adverse_60m": decision.get("avg_max_adverse_60m"),
            "avg_max_favorable_60m": decision.get("avg_max_favorable_60m"),
            "edge_ratio": decision.get("edge_ratio"),
            "expected_reward_risk": decision.get("expected_reward_risk"),
            "exhaustion_score": event.get("exhaustion_score"),
            "exhaustion_state": event.get("exhaustion_state"),
            "relative_strength_value": event.get("relative_strength_value"),
            "relative_strength_state": event.get("relative_strength_state"),
            "reason": decision.get("reason"),
            "risk_notes": json.dumps(risk_notes, separators=(",", ":")),
            "status": (
                "PENDING"
                if decision.get("signal") in {"LONG", "SHORT"}
                else "COMPLETED"
            ),
            "created_at_ms": now_ms,
            "updated_at_ms": now_ms,
        }
        fields = [field for field in LIQUIDATION_DECISION_FIELDS if field in payload]
        placeholders = ", ".join("?" for _ in fields)
        sql = f"INSERT INTO liquidation_decisions ({', '.join(fields)}) VALUES ({placeholders})"
        with self.connect() as conn:
            cur = conn.execute(sql, [payload[field] for field in fields])
            return int(cur.lastrowid)

    def get_recent_liquidation_decisions(
        self, limit: int = 100
    ) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM liquidation_decisions
                ORDER BY timestamp_ms DESC
                LIMIT ?
                """,
                [limit],
            ).fetchall()
            return [self.row_to_dict(row) for row in rows]

    def get_pending_liquidation_decisions(
        self, limit: int = 500
    ) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM liquidation_decisions
                WHERE status = 'PENDING' AND signal IN ('LONG', 'SHORT')
                ORDER BY timestamp_ms ASC
                LIMIT ?
                """,
                [limit],
            ).fetchall()
            return [self.row_to_dict(row) for row in rows]

    def upsert_liquidation_decision_outcome(
        self, decision_id: int, outcome: Dict[str, Any]
    ) -> None:
        payload = {
            field: outcome.get(field) for field in LIQUIDATION_DECISION_OUTCOME_FIELDS
        }
        payload["decision_id"] = decision_id
        fields = list(payload.keys())
        update_fields = [
            field for field in fields if field not in {"decision_id", "window_minutes"}
        ]
        sql = f"""
            INSERT INTO liquidation_decision_outcomes ({', '.join(fields)})
            VALUES ({', '.join('?' for _ in fields)})
            ON CONFLICT(decision_id, window_minutes) DO UPDATE SET
            {', '.join(f'{field}=excluded.{field}' for field in update_fields)}
        """
        with self.connect() as conn:
            conn.execute(sql, [payload[field] for field in fields])

    def update_liquidation_decision_status(self, decision_id: int, status: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE liquidation_decisions SET status = ?, updated_at_ms = ? WHERE id = ?",
                [status, time.time() * 1000, decision_id],
            )

    def get_liquidation_decision_outcomes(
        self, decision_id: int
    ) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM liquidation_decision_outcomes
                WHERE decision_id = ?
                ORDER BY window_minutes ASC
                """,
                [decision_id],
            ).fetchall()
            return [self.row_to_dict(row) for row in rows]

    @staticmethod
    def _profit_factor_from_returns(values: List[float]) -> float:
        positive = sum(value for value in values if value > 0)
        negative = abs(sum(value for value in values if value < 0))
        if negative <= 1e-6:
            return round(positive, 4) if positive > 0 else 0.0
        return round(positive / negative, 4)

    def rebuild_liquidation_decision_stats(self) -> int:
        with self.connect() as conn:
            rows = conn.execute("""
                SELECT d.signal, d.mode, d.confidence, d.stats_mode,
                       COALESCE(d.exhaustion_state, 'UNKNOWN') AS exhaustion_state,
                       COALESCE(d.relative_strength_state, 'UNKNOWN') AS relative_strength_state,
                       d.edge_score, d.expected_reward_risk,
                       o.window_minutes, o.return_pct, o.mfe_pct, o.mae_pct, o.outcome_type
                FROM liquidation_decisions d
                JOIN liquidation_decision_outcomes o ON o.decision_id = d.id
                """).fetchall()

        group_specs = {
            "all": lambda row: "all",
            "signal": lambda row: row["signal"] or "UNKNOWN",
            "mode": lambda row: row["mode"] or "UNKNOWN",
            "confidence": lambda row: row["confidence"] or "UNKNOWN",
            "stats_mode": lambda row: row["stats_mode"] or "UNKNOWN",
            "exhaustion_state": lambda row: row["exhaustion_state"] or "UNKNOWN",
            "relative_strength_state": lambda row: row["relative_strength_state"]
            or "UNKNOWN",
            "edge_score_bucket": lambda row: self._edge_score_bucket(row["edge_score"]),
        }
        groups: Dict[tuple, List[sqlite3.Row]] = {}
        for row in rows:
            for group_by, getter in group_specs.items():
                key = (group_by, getter(row), int(row["window_minutes"]))
                groups.setdefault(key, []).append(row)

        stats = []
        now_ms = time.time() * 1000
        for (group_by, group_value, window), group_rows in groups.items():
            returns = [float(row["return_pct"] or 0) for row in group_rows]
            mfes = [float(row["mfe_pct"] or 0) for row in group_rows]
            maes = [float(row["mae_pct"] or 0) for row in group_rows]
            edge_scores = [float(row["edge_score"] or 0) for row in group_rows]
            reward_risks = [
                float(row["expected_reward_risk"] or 0) for row in group_rows
            ]
            sample_size = len(group_rows)
            win_count = sum(1 for row in group_rows if row["outcome_type"] == "WIN")
            loss_count = sum(1 for row in group_rows if row["outcome_type"] == "LOSS")
            flat_count = sample_size - win_count - loss_count
            stats.append(
                {
                    "group_by": group_by,
                    "group_value": str(group_value),
                    "window_minutes": window,
                    "sample_size": sample_size,
                    "win_count": win_count,
                    "loss_count": loss_count,
                    "flat_count": flat_count,
                    "win_rate": (
                        round(win_count / sample_size * 100, 2) if sample_size else 0.0
                    ),
                    "avg_return_pct": self._avg(returns),
                    "median_return_pct": self._median(returns),
                    "avg_mfe_pct": self._avg(mfes),
                    "avg_mae_pct": self._avg(maes),
                    "profit_factor": self._profit_factor_from_returns(returns),
                    "avg_edge_score": self._avg(edge_scores),
                    "avg_expected_reward_risk": self._avg(reward_risks),
                    "updated_at_ms": now_ms,
                }
            )

        fields = list(LIQUIDATION_DECISION_STATS_FIELDS)
        update_fields = [
            field
            for field in fields
            if field not in {"group_by", "group_value", "window_minutes"}
        ]
        sql = f"""
            INSERT INTO liquidation_decision_stats ({', '.join(fields)})
            VALUES ({', '.join('?' for _ in fields)})
            ON CONFLICT(group_by, group_value, window_minutes) DO UPDATE SET
            {', '.join(f'{field}=excluded.{field}' for field in update_fields)}
        """
        with self.connect() as conn:
            for stat in stats:
                conn.execute(sql, [stat.get(field) for field in fields])
        return len(stats)

    @staticmethod
    def _edge_score_bucket(value: Any) -> str:
        try:
            score = float(value or 0)
        except (TypeError, ValueError):
            score = 0.0
        if score >= 80:
            return "80+"
        if score >= 60:
            return "60-80"
        if score >= 40:
            return "40-60"
        if score >= 20:
            return "20-40"
        return "0-20"

    def get_liquidation_decision_stats(self, limit: int = 500) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM liquidation_decision_stats
                ORDER BY window_minutes ASC, sample_size DESC, win_rate DESC
                LIMIT ?
                """,
                [limit],
            ).fetchall()
            return [self.row_to_dict(row) for row in rows]

    def insert_raw_liquidation_print(self, raw_print: Dict[str, Any]) -> int:
        now_ms = time.time() * 1000
        payload = dict(raw_print)
        payload.setdefault("source", "live")
        payload.setdefault("created_at_ms", now_ms)
        fields = [field for field in RAW_LIQUIDATION_PRINT_FIELDS if field in payload]
        placeholders = ", ".join("?" for _ in fields)
        sql = f"INSERT INTO raw_liquidation_prints ({', '.join(fields)}) VALUES ({placeholders})"
        with self.connect() as conn:
            cur = conn.execute(sql, [payload[field] for field in fields])
            return int(cur.lastrowid)

    def insert_liquidation_burst(self, burst: Dict[str, Any]) -> int:
        now_ms = time.time() * 1000
        payload = dict(burst)
        payload.setdefault("source", "live")
        payload.setdefault("status", "PENDING")
        payload.setdefault("is_correlated_child", 0)
        payload.setdefault("created_at_ms", now_ms)
        payload.setdefault("updated_at_ms", now_ms)
        fields = [field for field in LIQUIDATION_BURST_FIELDS if field in payload]
        placeholders = ", ".join("?" for _ in fields)
        sql = f"INSERT INTO liquidation_bursts ({', '.join(fields)}) VALUES ({placeholders})"
        with self.connect() as conn:
            cur = conn.execute(sql, [payload[field] for field in fields])
            return int(cur.lastrowid)

    def get_recent_liquidation_bursts(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT b.*,
                       o.window_minutes, o.return_pct, o.mfe_pct, o.mae_pct,
                       o.efficiency_ratio, o.outcome_type
                FROM liquidation_bursts b
                LEFT JOIN liquidation_burst_outcomes o ON o.burst_id = b.id
                ORDER BY b.burst_start_ts_ms DESC
                LIMIT ?
                """,
                [limit],
            ).fetchall()
            return [self.row_to_dict(row) for row in rows]

    def upsert_liquidation_burst_outcome(
        self, burst_id: int, outcome: Dict[str, Any]
    ) -> None:
        now_ms = time.time() * 1000
        payload = {
            field: outcome.get(field) for field in LIQUIDATION_BURST_OUTCOME_FIELDS
        }
        payload["burst_id"] = burst_id
        if payload.get("created_at_ms") is None:
            payload["created_at_ms"] = now_ms
        fields = list(payload.keys())
        identity = {"burst_id", "window_minutes"}
        update_fields = [field for field in fields if field not in identity]
        sql = f"""
            INSERT INTO liquidation_burst_outcomes ({', '.join(fields)})
            VALUES ({', '.join('?' for _ in fields)})
            ON CONFLICT(burst_id, window_minutes) DO UPDATE SET
            {', '.join(f'{field}=excluded.{field}' for field in update_fields)}
        """
        with self.connect() as conn:
            conn.execute(sql, [payload[field] for field in fields])

    def has_recent_liquidation_burst(
        self, symbol: str, direction: str, since_ms: float
    ) -> bool:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM liquidation_bursts
                WHERE symbol = ? AND direction = ? AND burst_start_ts_ms >= ?
                  AND status IN ('PENDING', 'ACTIVE')
                LIMIT 1
                """,
                [symbol, direction, since_ms],
            ).fetchone()
            return row is not None

    def get_pending_liquidation_bursts(self, limit: int = 500) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM liquidation_bursts
                WHERE status = 'PENDING'
                ORDER BY burst_start_ts_ms ASC
                LIMIT ?
                """,
                [limit],
            ).fetchall()
            return [self.row_to_dict(row) for row in rows]

    def update_liquidation_burst_status(self, burst_id: int, status: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE liquidation_bursts SET status = ? WHERE id = ?",
                [status, burst_id],
            )

    def get_liquidation_burst_outcomes(self, burst_id: int) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM liquidation_burst_outcomes
                WHERE burst_id = ?
                ORDER BY window_minutes ASC
                """,
                [burst_id],
            ).fetchall()
            return [self.row_to_dict(row) for row in rows]

    def get_liquidation_burst_by_id(self, burst_id: int) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM liquidation_bursts
                WHERE id = ?
                """,
                [burst_id],
            ).fetchone()
            return self.row_to_dict(row) if row else None

    def liquidation_burst_migration_audit(
        self, source: str = "migration"
    ) -> Dict[str, Any]:
        with self.connect() as conn:
            raw = conn.execute(
                """
                SELECT COUNT(*) AS count, COALESCE(SUM(usd_notional), 0) AS total
                FROM raw_liquidation_prints
                WHERE source = ?
                """,
                [source],
            ).fetchone()
            bursts = conn.execute(
                """
                SELECT COUNT(*) AS count, COALESCE(SUM(total_liq_usd), 0) AS total
                FROM liquidation_bursts
                WHERE source = ?
                """,
                [source],
            ).fetchone()
        raw_total = float(raw["total"] or 0)
        burst_total = float(bursts["total"] or 0)
        return {
            "source": source,
            "raw_count": int(raw["count"] or 0),
            "burst_count": int(bursts["count"] or 0),
            "raw_total_usd": raw_total,
            "burst_total_usd": burst_total,
            "notional_diff": round(raw_total - burst_total, 8),
            "checksum_ok": abs(raw_total - burst_total) < 0.000001,
        }

    def has_recent_liquidation_event(
        self, symbol: str, direction: str, since_ms: float, statuses: Iterable[str]
    ) -> bool:
        placeholders = ", ".join("?" for _ in statuses)
        sql = f"""
            SELECT 1 FROM liquidation_events
            WHERE symbol = ? AND direction = ? AND timestamp_ms >= ?
              AND status IN ({placeholders})
            LIMIT 1
        """
        with self.connect() as conn:
            row = conn.execute(sql, [symbol, direction, since_ms, *statuses]).fetchone()
            return row is not None

    def get_pending_liquidation_events(self, limit: int = 500) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM liquidation_events
                WHERE status = 'PENDING'
                ORDER BY timestamp_ms ASC
                LIMIT ?
                """,
                [limit],
            ).fetchall()
            return [self.row_to_dict(row) for row in rows]

    def upsert_liquidation_outcome(
        self, event_id: int, outcome: Dict[str, Any]
    ) -> None:
        payload = {field: outcome.get(field) for field in LIQUIDATION_OUTCOME_FIELDS}
        payload["event_id"] = event_id
        fields = list(payload.keys())
        update_fields = [field for field in fields if field != "event_id"]
        sql = f"""
            INSERT INTO liquidation_event_outcomes ({', '.join(fields)})
            VALUES ({', '.join('?' for _ in fields)})
            ON CONFLICT(event_id) DO UPDATE SET
            {', '.join(f'{field}=excluded.{field}' for field in update_fields)}
        """
        with self.connect() as conn:
            conn.execute(sql, [payload[field] for field in fields])

    def update_liquidation_event_status(self, event_id: int, status: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE liquidation_events SET status = ?, updated_at_ms = ? WHERE id = ?",
                [status, time.time() * 1000, event_id],
            )

    def replace_liquidation_stats(self, stats: List[Dict[str, Any]]) -> None:
        fields = list(LIQUIDATION_STATS_FIELDS)
        identity = {
            "direction",
            "liq_size_bucket",
            "liq_imbalance_bucket",
            "price_move_bucket",
            "volume_bucket",
            "oi_bucket",
        }
        update_fields = [field for field in fields if field not in identity]
        sql = f"""
            INSERT INTO liquidation_event_stats_cache ({', '.join(fields)})
            VALUES ({', '.join('?' for _ in fields)})
            ON CONFLICT(direction, liq_size_bucket, liq_imbalance_bucket, price_move_bucket, volume_bucket, oi_bucket)
            DO UPDATE SET {', '.join(f'{field}=excluded.{field}' for field in update_fields)}
        """
        with self.connect() as conn:
            for stat in stats:
                conn.execute(sql, [stat.get(field) for field in fields])

    def get_liquidation_stats(self, limit: int = 500) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM liquidation_event_stats_cache
                ORDER BY sample_size DESC, prob_continuation_2pct DESC
                LIMIT ?
                """,
                [limit],
            ).fetchall()
            return [self.row_to_dict(row) for row in rows]

    def get_recent_liquidation_events(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT e.*,
                       o.future_return_5m, o.future_return_15m,
                       o.future_return_30m, o.future_return_60m,
                       o.future_return_120m,
                       o.max_favorable_5m, o.max_favorable_15m,
                       o.max_favorable_30m, o.max_favorable_60m,
                       o.max_favorable_120m,
                       o.max_adverse_5m, o.max_adverse_15m,
                       o.max_adverse_30m, o.max_adverse_60m,
                       o.max_adverse_120m,
                       o.price_after_5m, o.price_after_15m,
                       o.price_after_30m, o.price_after_60m,
                       o.price_after_120m,
                       o.mean_reversion_5m, o.mean_reversion_15m,
                       o.mean_reversion_30m, o.mean_reversion_60m,
                       o.mean_reversion_120m
                FROM liquidation_events e
                LEFT JOIN liquidation_event_outcomes o ON o.event_id = e.id
                ORDER BY e.timestamp_ms DESC
                LIMIT ?
                """,
                [limit],
            ).fetchall()
            return [self.row_to_dict(row) for row in rows]

    @staticmethod
    def _avg(values: List[float]) -> float:
        values = [value for value in values if value is not None]
        return round(sum(values) / len(values), 4) if values else 0.0

    @staticmethod
    def _median(values: List[float]) -> float:
        values = [value for value in values if value is not None]
        return round(statistics.median(values), 4) if values else 0.0

    @staticmethod
    def _probability(values: List[float], threshold: float) -> float:
        values = [value for value in values if value is not None]
        if not values:
            return 0.0
        return round(
            (sum(1 for value in values if value >= threshold) / len(values)) * 100, 2
        )

    def get_liquidation_similarity_stats(
        self, event: Dict[str, Any], window_minutes: int = 60
    ) -> Optional[Dict[str, Any]]:
        strict_where = """
            e.status = 'COMPLETED'
            AND e.symbol = ?
            AND e.direction = ?
            AND e.liq_size_bucket = ?
            AND e.liq_imbalance_bucket = ?
            AND e.price_move_bucket = ?
            AND e.volume_bucket = ?
            AND e.oi_bucket = ?
        """
        strict_params = [
            event.get("symbol"),
            event.get("direction"),
            event.get("liq_size_bucket"),
            event.get("liq_imbalance_bucket"),
            event.get("price_move_bucket"),
            event.get("volume_bucket"),
            event.get("oi_bucket"),
        ]
        broad_where = """
            e.status = 'COMPLETED'
            AND e.direction = ?
            AND e.liq_size_bucket = ?
            AND e.liq_imbalance_bucket = ?
            AND e.price_move_bucket = ?
            AND e.volume_bucket = ?
            AND e.oi_bucket = ?
            AND COALESCE(e.market_cap_bucket, 'unknown') = COALESCE(?, 'unknown')
        """
        broad_params = [
            event.get("direction"),
            event.get("liq_size_bucket"),
            event.get("liq_imbalance_bucket"),
            event.get("price_move_bucket"),
            event.get("volume_bucket"),
            event.get("oi_bucket"),
            event.get("market_cap_bucket") or "unknown",
        ]
        rows = self._query_liquidation_similarity(strict_where, strict_params)
        stats_mode = "strict"
        if len(rows) < 20:
            rows = self._query_liquidation_similarity(broad_where, broad_params)
            stats_mode = "broad"
        if not rows:
            return None
        return self._build_liquidation_similarity_stats(
            rows, event.get("direction"), stats_mode, window_minutes
        )

    def _query_liquidation_similarity(
        self, where_clause: str, params: List[Any]
    ) -> List[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                f"""
                SELECT e.*, o.*
                FROM liquidation_events e
                JOIN liquidation_event_outcomes o ON o.event_id = e.id
                WHERE {where_clause}
                """,
                params,
            ).fetchall()

    def _build_liquidation_similarity_stats(
        self,
        rows: List[sqlite3.Row],
        direction: str,
        stats_mode: str,
        window_minutes: int,
    ) -> Dict[str, Any]:
        returns = [float(row[f"future_return_{window_minutes}m"] or 0) for row in rows]
        continuations = [
            float(row[f"max_favorable_{window_minutes}m"] or 0) for row in rows
        ]
        reversions = [
            float(row[f"mean_reversion_{window_minutes}m"] or 0) for row in rows
        ]
        continuation_count = sum(1 for value in continuations if value >= 1)
        mean_reversion_count = sum(1 for value in reversions if value >= 1)
        sample_size = len(rows)
        avg_return_60m = self._avg(
            [float(row["future_return_60m"] or 0) for row in rows]
        )
        median_return_60m = self._median(
            [float(row["future_return_60m"] or 0) for row in rows]
        )
        avg_max_favorable_60m = self._avg(
            [float(row["max_favorable_60m"] or 0) for row in rows]
        )
        avg_max_adverse_60m = self._avg(
            [float(row["max_adverse_60m"] or 0) for row in rows]
        )
        adverse_abs = abs(avg_max_adverse_60m)
        edge_ratio = (
            round(abs(median_return_60m) / adverse_abs, 4)
            if adverse_abs > 1e-6
            else 0.0
        )
        expected_reward_risk = (
            round(abs(avg_max_favorable_60m) / adverse_abs, 4)
            if adverse_abs > 1e-6
            else 0.0
        )
        win_rate = round(
            max(continuation_count, mean_reversion_count) / sample_size * 100, 2
        )
        return {
            "stats_mode": stats_mode,
            "sample_size": sample_size,
            "continuation_count": continuation_count,
            "mean_reversion_count": mean_reversion_count,
            "continuation_probability": round(
                continuation_count / sample_size * 100, 2
            ),
            "mean_reversion_probability": round(
                mean_reversion_count / sample_size * 100, 2
            ),
            "win_rate": win_rate,
            "average_return": self._avg(returns),
            "median_return": self._median(returns),
            "avg_return_15m": self._avg(
                [float(row["future_return_15m"] or 0) for row in rows]
            ),
            "avg_return_60m": avg_return_60m,
            "median_return_15m": self._median(
                [float(row["future_return_15m"] or 0) for row in rows]
            ),
            "median_return_60m": median_return_60m,
            "avg_max_favorable_60m": avg_max_favorable_60m,
            "avg_max_adverse_60m": avg_max_adverse_60m,
            "edge_ratio": edge_ratio,
            "expected_reward_risk": expected_reward_risk,
            "direction": direction,
        }

    def get_matching_liquidation_stats(
        self, event: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM liquidation_event_stats_cache
                WHERE direction = ?
                  AND liq_size_bucket = ?
                  AND liq_imbalance_bucket = ?
                  AND price_move_bucket = ?
                  AND volume_bucket = ?
                  AND oi_bucket = ?
                """,
                [
                    event.get("direction"),
                    event.get("liq_size_bucket"),
                    event.get("liq_imbalance_bucket"),
                    event.get("price_move_bucket"),
                    event.get("volume_bucket"),
                    event.get("oi_bucket"),
                ],
            ).fetchone()
            return self.row_to_dict(row) if row else None

    def insert_liquidation_burst_stat(self, stat: Dict[str, Any]) -> int:
        now_ms = time.time() * 1000
        payload = dict(stat)
        payload.setdefault("created_at_ms", now_ms)
        fields = [field for field in LIQUIDATION_BURST_STATS_FIELDS if field in payload]
        placeholders = ", ".join("?" for _ in fields)
        sql = f"INSERT INTO liquidation_burst_stats ({', '.join(fields)}) VALUES ({placeholders})"
        with self.connect() as conn:
            cur = conn.execute(sql, [payload[field] for field in fields])
            return int(cur.lastrowid)

    def get_liquidation_burst_stats(self, limit: int = 500) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM liquidation_burst_stats
                ORDER BY sample_size DESC, win_rate DESC
                LIMIT ?
                """,
                [limit],
            ).fetchall()
            return [self.row_to_dict(row) for row in rows]
