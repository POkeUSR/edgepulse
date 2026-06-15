# Metrics And Data Contracts

This file describes the data currently collected by the scanner and how an AI
agent should interpret it when building decision logic.

## 1. Live Market State

Source: Bybit Spot WebSocket.

Topics:

```text
tickers.{SYMBOL}
publicTrade.{SYMBOL}
orderbook.50.{SYMBOL}
```

Storage:

```text
realtime:{SYMBOL}
```

Fields:

```text
last_price
```

Latest ticker price. This is the primary current market price.

```text
last_update
```

Unix timestamp in milliseconds. Used for freshness checks.

```text
minute_vol
```

Accumulated public trade volume for the current minute. Reset to `0` after
minute rollover.

```text
total_cvd
```

Cumulative volume delta. Buy volume is added, sell volume is subtracted.

```text
bid_depth
ask_depth
```

Order book depth inside `0.5%` of the current price:

```text
bid_depth = sum bids where price >= last_price * 0.995
ask_depth = sum asks where price <= last_price * 1.005
```

```text
liquidations
```

Accumulated liquidation USD notional for the symbol.

```text
liquidation_update
```

Timestamp of the latest liquidation update.

```text
last_liquidation_member
```

Technical identifier for the latest liquidation print.

```text
open_interest
open_interest_update
```

Open interest and its update timestamp. The fields are part of the data model
and used by downstream logic; verify at runtime whether the current process is
actively filling them.

## 2. Minute History

Source: `RedisStorage.rollover_minute()` and startup OHLCV loading.

Storage:

```text
hist:timestamp:{SYMBOL}
hist:price:{SYMBOL}
hist:close:{SYMBOL}
hist:high:{SYMBOL}
hist:low:{SYMBOL}
hist:vol:{SYMBOL}
hist:quote_vol:{SYMBOL}
hist:open_interest:{SYMBOL}
```

Meaning:

```text
timestamp
```

Minute point timestamp.

```text
price
close
```

Price at rollover time. In live rollover, `price` and `close` are the same.

```text
high
low
```

Historical high and low. During live rollover these are currently written as
the same value as `price`, but startup OHLCV can provide real candles.

```text
vol
```

Minute volume from `minute_vol`.

```text
quote_vol
```

`price * volume`.

```text
open_interest
```

Open interest at rollover time.

History limit is controlled by `HISTORY_LIMIT_MINUTES`.

## 3. Data Quality

Every `RedisStorage.get_context(symbol)` response includes:

```text
context["quality"]
```

Fields:

```text
symbol
is_usable
last_update_age_ms
history_latest_age_ms
history_fresh
history_monotonic
history_gap_count
history_lengths_aligned
has_depth
has_enough_history
history_points
skip_reasons
```

Important rule for AI logic: if `is_usable` is false, the symbol should normally
be skipped.

Known skip reasons:

```text
missing_realtime
realtime_stale
missing_price
history_lengths_misaligned
insufficient_history
history_stale
history_gapped
history_non_monotonic
```

## 4. Raw Liquidation Prints

Source: Bybit Linear WebSocket.

Topic:

```text
allLiquidation.{SYMBOL}
```

Redis storage:

```text
liq:events:{SYMBOL}
```

SQLite storage:

```text
raw_liquidation_prints
```

Raw print fields:

```text
symbol
ts_ms
position_side
direction
price
qty
usd_notional
source
created_at_ms
```

Interpretation:

```text
position_side = Buy  -> LONG_FLUSH
position_side = Sell -> SHORT_SQUEEZE
```

```text
usd_notional = price * qty
```

Rolling liquidation context:

```text
symbol
window_minutes
long_liq_usd
short_liq_usd
total_liq_usd
event_count
latest_timestamp_ms
```

## 5. Simple Liquidation Alerts

Created by `liquidation_alerts.py`.

Payload:

```text
type = liquidation_alert
symbol
status
direction
score
price
price_change_5m_pct
long_liq_usd
short_liq_usd
total_liq_usd
imbalance_ratio
window_minutes
timestamp
reasoning
```

Logic:

```text
SHORT_SQUEEZE:
short_liq_usd >> long_liq_usd
price_change_5m_pct > 0
status = BULLISH
direction = up

LONG_FLUSH:
long_liq_usd >> short_liq_usd
price_change_5m_pct < 0
status = BEARISH
direction = down
```

Score:

```text
abs(price_change_pct) + min(100, imbalance_ratio * 10)
```

## 6. Super Alerts

Created by `super_alerts.py`.

Payload:

```text
type = super_alert
symbol
direction
change_pct
score
price
reference_price
window_minutes
volume_ratio_60m
reference_age_minutes
history_freshness_status
history_gap_count
reference_window_start_ms
reference_window_end_ms
timestamp
reasoning
```

Interpretation:

```text
direction = up
```

Price moved up from the window low.

```text
direction = down
```

Price moved down from the window high.

```text
reference_price
```

Window low for upward moves, window high for downward moves.

```text
volume_ratio_60m
```

Average volume over the last 5 minutes divided by average volume over the
previous 60 minutes.

## 7. Normal Scanner Alerts

Created by `main.py -> scan_symbol()`.

Payload:

```text
symbol
score
price
reasoning
timestamp
debug
```

Debug raw values:

```text
z_score
squeeze
absorption
relative_strength
```

Debug filter status:

```text
wash_filter_passed
squeeze
absorption_bullish
relative_strength_gt_0_05
```

Inputs:

```text
z_score
```

Z-score of the latest volume relative to historical volume.

```text
squeeze
```

Bollinger squeeze. True when the current band width is the minimum over the
recent 100-period window.

```text
absorption
```

Bullish when price is flat or falling while CVD is rising.

```text
relative_strength
```

Symbol 60-minute return minus BTC 60-minute return.

```text
wash_filter
```

Rejects symbols where `minute_vol / (bid_depth + ask_depth)` is too high.

## 8. Statistical Impulse Events

SQLite table:

```text
events
```

Fields:

```text
id
symbol
timestamp_ms
direction
current_price
price_change_5m
price_change_15m
price_change_30m
volume_ratio_60m
vwap_60m
vwap_120m
vwap_distance_60m_pct
vwap_distance_120m_pct
atr_15m_pct
impulse_atr_15m
open_interest
open_interest_change_5m
open_interest_change_15m
open_interest_change_30m
volume_bucket
vwap_bucket
oi_bucket
oi_price_regime
status
created_at_ms
updated_at_ms
```

Directions:

```text
UP_IMPULSE
DOWN_IMPULSE
```

Buckets:

```text
volume_bucket:
<1.5x, 1.5-2x, 2-3x, 3-5x, 5-10x, 10x+

vwap_bucket:
0-1%, 1-2%, 2-4%, 4-8%, 8%+

oi_bucket:
strong_rising, rising, flat, falling

oi_price_regime:
neutral
long_build_up
short_squeeze
short_build_up
long_squeeze
```

## 9. Statistical Event Outcomes

SQLite table:

```text
event_outcomes
```

Fields:

```text
event_id
symbol
event_timestamp_ms
future_return_5m
future_return_15m
future_return_30m
future_return_60m
future_return_120m
max_favorable_5m
max_favorable_15m
max_favorable_30m
max_favorable_60m
max_favorable_120m
max_adverse_5m
max_adverse_15m
max_adverse_30m
max_adverse_60m
max_adverse_120m
pullback_or_bounce_5m
pullback_or_bounce_15m
pullback_or_bounce_30m
pullback_or_bounce_60m
pullback_or_bounce_120m
completed_at_ms
```

Outcome windows:

```text
5m, 15m, 30m, 60m, 120m
```

## 10. Statistical Group Stats

SQLite table:

```text
event_stats_cache
```

Fields:

```text
direction
volume_bucket
vwap_bucket
oi_bucket
oi_price_regime
sample_size
prob_pullback_or_bounce_1pct
prob_pullback_or_bounce_2pct
prob_pullback_or_bounce_3pct
prob_pullback_or_bounce_5pct
prob_continuation_1pct
prob_continuation_2pct
prob_continuation_3pct
prob_continuation_5pct
avg_return_30m
avg_return_60m
avg_return_120m
median_return_30m
median_return_60m
median_return_120m
avg_max_adverse_60m
avg_max_favorable_60m
bias
confidence
updated_at_ms
```

## 11. Liquidation AI Events

SQLite table:

```text
liquidation_events
```

Fields:

```text
id
symbol
timestamp_ms
direction
event_price
price_change_5m
price_change_15m
volume_ratio_60m
long_liq_usd_5m
short_liq_usd_5m
total_liq_usd_5m
liq_imbalance_ratio
liq_event_count_5m
bid_depth
ask_depth
depth_imbalance
volume_depth_ratio
open_interest
open_interest_change_15m
market_cap
cmc_rank
volume_24h
percent_change_24h
circulating_supply
market_cap_bucket
liq_size_bucket
liq_imbalance_bucket
price_move_bucket
volume_bucket
oi_bucket
exhaustion_score
exhaustion_state
exhaustion_reasons
relative_strength_value
relative_strength_state
status
created_at_ms
updated_at_ms
```

Directions:

```text
SHORT_SQUEEZE
LONG_FLUSH
```

Buckets:

```text
liq_size_bucket:
0-100k, 100k-500k, 500k-1m, 1m-5m, 5m+

liq_imbalance_bucket:
<3x, 3-5x, 5-10x, 10x+

price_move_bucket:
<1%, 1-2%, 2-4%, 4-8%, 8%+

volume_bucket:
<1.5x, 1.5-3x, 3-5x, 5-10x, 10x+

oi_bucket:
strong_rising, rising, flat, falling

market_cap_bucket:
unknown, <10m, 10-100m, 100m-1b, 1-10b, 10b+
```

## 12. Liquidation AI Outcomes

SQLite table:

```text
liquidation_event_outcomes
```

Fields:

```text
event_id
symbol
event_timestamp_ms
price_after_5m
price_after_15m
price_after_30m
price_after_60m
price_after_120m
future_return_5m
future_return_15m
future_return_30m
future_return_60m
future_return_120m
max_favorable_5m
max_favorable_15m
max_favorable_30m
max_favorable_60m
max_favorable_120m
max_adverse_5m
max_adverse_15m
max_adverse_30m
max_adverse_60m
max_adverse_120m
mean_reversion_5m
mean_reversion_15m
mean_reversion_30m
mean_reversion_60m
mean_reversion_120m
completed_at_ms
```

## 13. Liquidation AI Stats

SQLite table:

```text
liquidation_event_stats_cache
```

Fields:

```text
direction
liq_size_bucket
liq_imbalance_bucket
price_move_bucket
volume_bucket
oi_bucket
market_cap_bucket
stats_mode
sample_size
continuation_count
mean_reversion_count
continuation_probability
mean_reversion_probability
prob_mean_reversion_1pct
prob_mean_reversion_2pct
prob_mean_reversion_3pct
prob_continuation_1pct
prob_continuation_2pct
prob_continuation_3pct
avg_return_15m
avg_return_60m
median_return_15m
median_return_60m
avg_max_adverse_60m
avg_max_favorable_60m
bias
confidence
updated_at_ms
```

## 14. Liquidation Decisions

SQLite table:

```text
liquidation_decisions
```

Fields:

```text
id
event_id
symbol
timestamp_ms
signal
mode
confidence
edge_score
entry_price
expected_window
sample_size
stats_mode
continuation_probability
mean_reversion_probability
median_return_60m
avg_max_adverse_60m
avg_max_favorable_60m
edge_ratio
expected_reward_risk
exhaustion_score
exhaustion_state
relative_strength_value
relative_strength_state
reason
risk_notes
status
created_at_ms
updated_at_ms
```

Allowed signals:

```text
LONG
SHORT
WATCH
```

Allowed modes:

```text
CONTINUATION
MEAN_REVERSION
NO_EDGE
INSUFFICIENT_HISTORY
BAD_DATA
BAD_RISK_REWARD
```

`WATCH` decisions are stored as completed immediately. `LONG` and `SHORT`
decisions stay pending until outcome windows are processed.

## 15. Liquidation Decision Outcomes

SQLite table:

```text
liquidation_decision_outcomes
```

Fields:

```text
id
decision_id
event_id
symbol
signal
window_minutes
entry_price
end_price
price_return_pct
return_pct
mfe_pct
mae_pct
outcome_type
completed_at_ms
created_at_ms
```

Outcome windows:

```text
5m, 15m, 30m, 60m, 120m
```

Outcome types:

```text
WIN
LOSS
FLAT
```

`price_return_pct` is raw price movement from entry. `return_pct` is normalized
for the trade direction: falling price is positive for `SHORT`, rising price is
positive for `LONG`.

## 16. Liquidation Decision Performance Stats

SQLite table:

```text
liquidation_decision_stats
```

Grouping dimensions:

```text
all
signal
mode
confidence
stats_mode
exhaustion_state
relative_strength_state
edge_score_bucket
```

Fields:

```text
group_by
group_value
window_minutes
sample_size
win_count
loss_count
flat_count
win_rate
avg_return_pct
median_return_pct
avg_mfe_pct
avg_mae_pct
profit_factor
avg_edge_score
avg_expected_reward_risk
updated_at_ms
```

Purpose: measure which decision filters actually work before any automation is
considered.

## 17. Liquidation Bursts

SQLite table:

```text
liquidation_bursts
```

Fields:

```text
id
symbol
direction
position_side
burst_start_ts_ms
burst_end_ts_ms
duration_ms
event_count
total_liq_usd
max_single_liq_usd
vwap_liq_price
price_at_start
price_at_end
price_change_during_burst_pct
event_price
source
is_correlated_child
parent_burst_id
decision
confidence
decision_basis
decision_reason
sample_size
status
created_at_ms
updated_at_ms
```

Meaning: a burst aggregates nearby raw liquidation prints into a single event.

## 18. Liquidation Burst Outcomes

SQLite table:

```text
liquidation_burst_outcomes
```

Fields:

```text
burst_id
symbol
window_minutes
entry_price
end_price
return_pct
mfe_pct
mae_pct
time_to_peak_ms
time_to_trough_ms
efficiency_ratio
outcome_type
completed_at_ms
created_at_ms
```

Outcome types:

```text
CONTINUATION
MEAN_REVERSION
NEUTRAL
```

## 19. Liquidation Burst Stats

SQLite table:

```text
liquidation_burst_stats
```

Fields:

```text
direction
window_minutes
similarity_basis
sample_size
win_rate
continuation_probability
mean_reversion_probability
neutral_probability
avg_return_pct
median_return_pct
std_return_pct
avg_mfe_pct
avg_mae_pct
edge_ratio
profit_factor
created_at_ms
```

## 20. CoinMarketCap Context

Source: CoinMarketCap API.

Redis cache:

```text
cmc:context:{SYMBOL}
```

Fields:

```text
symbol
base_asset
market_cap
cmc_rank
volume_24h
percent_change_24h
circulating_supply
market_cap_bucket
updated_at_ms
```

Used by liquidation AI for market-cap-aware similarity matching.

## 21. Redis Streams And Pub/Sub

Live browser Pub/Sub channels:

```text
scanner_alerts
telegram_alerts
statistical_events
```

Redis Streams:

```text
signal_analytics
telegram_alerts
signal_confirmations
```

`signal_analytics` stores the full payload for:

```text
super_alert
liquidation_alert
```

For normal scanner alerts it stores:

```text
symbol
score
price
timestamp
reasoning
intelligence
```

`signal_confirmations` fields:

```text
symbol
entry_price
current_price
move_pct
outcome
source_timestamp
evaluated_at
tier
risk_level
```

Confirmation outcomes:

```text
CONFIRMED
FAILED
TRAP
UNRESOLVED
```

## 22. System Health And Metrics

Redis keys:

```text
health:heartbeat:Engine
health:heartbeat:Streamer
system:metrics
```

Known metrics:

```text
msgs_per_sec
liquidation_events_received
liquidation_events_per_minute
subscription_errors
liquidation_subscription_errors
loop_latency_ms
liquidation_alerts_created
stat_events_created
stat_events_completed
stat_groups
```

## 23. Recommended AI Agent Data Model

The AI agent should treat the data as layers:

```text
Layer 1: market state
last_price, minute_vol, bid_depth, ask_depth, total_cvd, open_interest

Layer 2: aligned minute history
timestamp, price, close, high, low, volume, quote_volume, open_interest

Layer 3: quality gate
is_usable, skip_reasons, freshness, gaps, depth availability

Layer 4: derived market features
price_change_5m/15m/30m
volume_ratio_60m
VWAP distance
ATR
impulse_atr
relative strength vs BTC
orderbook imbalance
volume_depth_ratio
open interest changes

Layer 5: liquidation pressure
long_liq_usd
short_liq_usd
total_liq_usd
imbalance_ratio
event_count
burst metrics

Layer 6: context enrichment
market_cap
cmc_rank
volume_24h
percent_change_24h
market_cap_bucket

Layer 7: historical outcome memory
future returns
MFE / MAE
mean reversion probability
continuation probability
sample size
confidence
bias
```

Recommended decision flow:

```text
1. Reject unusable data with context["quality"].
2. Build a snapshot from current market state and aligned history.
3. Add liquidation pressure and external market context.
4. Bucket the snapshot into comparable regimes.
5. Query historical outcomes for similar regimes.
6. Use probability, sample size, and confidence before emitting LONG/SHORT/WATCH.
```
