# Decision Engine Audit

This file compares the planned decision engine in `DECISION_ENGINE.md` with the
current codebase.

## Summary

Current status:

```text
Event collection: ready
Liquidation event snapshots: ready
Historical outcomes: ready
Similarity stats: ready for event-level model
Decision logic: ready for analytics mode
Decision persistence: ready
Decision outcome tracking: ready
Decision performance stats: ready
Liquidation burst decisioning: still secondary
Risk/reward scoring: implemented
Relative strength filter: connected to liquidation decisions
Exhaustion filter: connected to liquidation decisions
Long-term minute snapshots: missing
```

The strongest existing path is:

```text
liquidation_events -> liquidation_event_outcomes -> similarity stats -> decision
-> liquidation_decisions -> liquidation_decision_outcomes -> decision performance stats
```

The planned first strategy is:

```text
liquidation_bursts -> burst outcomes -> burst stats -> decision
```

That second path exists structurally, but it is not yet strong enough for the
planned decision engine.

## Implemented Since Audit Start

The following items have been implemented:

```text
Strict/broad similarity matching now includes:
symbol
direction
liq_size_bucket
liq_imbalance_bucket
price_move_bucket
volume_bucket
oi_bucket
market_cap_bucket

Decision output now uses:
LONG
SHORT
WATCH

Decision output now includes:
mode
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
risk_notes
exhaustion_score
exhaustion_state
relative_strength_value
relative_strength_state

New persisted tables:
liquidation_decisions
liquidation_decision_outcomes
liquidation_decision_stats

New API endpoints:
/api/liquidation-decisions/recent
/api/liquidation-decision/{decision_id}/outcomes
/api/liquidation-decision-stats
```

## Already Implemented

### Live Data Collection

Implemented in:

```text
data_stream.py
storage.py
```

Available:

```text
spot tickers
public trades
order book depth
linear liquidation stream
raw liquidation prints
minute history rollover
data quality checks
```

### Data Quality Gate

Implemented in:

```text
data_quality.py
storage.py
```

Already checks:

```text
realtime freshness
history freshness
history monotonicity
history gaps
history length alignment
price availability
depth availability
minimum history
```

This matches the decision engine requirement that bad data should produce
`WATCH`.

### Liquidation Event Snapshots

Implemented in:

```text
liquidation_events.py
event_store.py
```

Already captured:

```text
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
```

This is close to the required snapshot contract.

### Liquidation Event Outcomes

Implemented in:

```text
LiquidationOutcomeTracker
liquidation_event_outcomes
```

Already tracks:

```text
5m
15m
30m
60m
120m
```

Already calculates:

```text
future_return
price_after
max_favorable
max_adverse
mean_reversion
```

### Historical Similarity For Liquidation Events

Implemented in:

```text
EventStore.get_liquidation_similarity_stats()
EventStore.get_matching_liquidation_stats()
LiquidationStatsEngine
```

Already returns:

```text
sample_size
continuation_count
mean_reversion_count
continuation_probability
mean_reversion_probability
avg_return_15m
avg_return_60m
median_return_15m
median_return_60m
avg_max_favorable_60m
avg_max_adverse_60m
stats_mode
win_rate
edge_ratio
expected_reward_risk
```

### Basic Decision Logic

Implemented in:

```text
liquidation_decision.py
```

Already supports:

```text
sample size gate
continuation threshold
mean reversion threshold
LONG / SHORT / WATCH
LOW / MEDIUM / HIGH confidence
risk/reward warnings
edge_score
exhaustion adjustment
relative strength adjustment
```

Current mapping:

```text
SHORT_SQUEEZE + continuation   -> LONG
SHORT_SQUEEZE + mean reversion -> SHORT

LONG_FLUSH + continuation      -> SHORT
LONG_FLUSH + mean reversion    -> LONG
```

This matches the planned matrix.

### Relative Strength / Trap / Market Context

Implemented in:

```text
intelligence.py
analytics.py
main.py
```

Available:

```text
relative strength vs BTC
market BTC context
structure state
trap probability
risk level
setup classification
```

Relative strength is now connected to liquidation AI decisioning through
`relative_strength_value` and `relative_strength_state`.

### CoinMarketCap Context

Implemented in:

```text
market_context.py
main.py
```

Available:

```text
market_cap
cmc_rank
volume_24h
percent_change_24h
circulating_supply
market_cap_bucket
```

Already used in liquidation event snapshots and similarity stats.

## Partially Implemented

### Strict / Broad Similarity

Planned strict match:

```text
same symbol
same direction
same liq_size_bucket
same liq_imbalance_bucket
same price_move_bucket
same volume_bucket
same oi_bucket
```

Current strict match:

```text
same symbol
same direction
same liq_size_bucket
```

Planned broad match:

```text
same direction
same liq_size_bucket
same liq_imbalance_bucket
same price_move_bucket
same volume_bucket
same oi_bucket
same market_cap_bucket
```

Current broad match:

```text
same direction
same liq_size_bucket
same market_cap_bucket
same volume_bucket
same oi_bucket
```

Missing from similarity lookup:

```text
liq_imbalance_bucket
price_move_bucket
```

Current strict matching may be too loose in one dimension and too narrow in
another: it requires same symbol, but ignores imbalance, price move, volume, and
OI buckets.

### Risk / Reward

Planned:

```text
median_return_60m vs avg_max_adverse_60m
expected reward / expected risk
late entry penalty
data quality penalty
edge_score
```

Current:

```text
sample size gate
probability threshold
optional win_rate / edge_ratio checks when fields exist
basic spread/depth warnings
```

Issue:

```text
get_liquidation_similarity_stats() does not return win_rate or edge_ratio
```

So the current decision function often cannot fully apply its own risk filters.

### Liquidation Burst Storage

Implemented:

```text
raw_liquidation_prints
liquidation_bursts
liquidation_burst_outcomes
liquidation_burst_stats
LiquidationBurstAggregator
LiquidationBurstOutcomeTracker
LiquidationBurstStatsEngine
```

But current burst stats grouping is too weak:

```text
direction
volume_bucket
market_regime
```

The burst table does not currently store the full snapshot buckets in first-class
columns. `maybe_create_burst()` prefixes snapshot fields as `snapshot_*`, but
`insert_liquidation_burst()` only persists fields defined in
`LIQUIDATION_BURST_FIELDS`, so those snapshot fields are not stored.

Result:

```text
burst-level historical decisioning is not ready
```

### Exhaustion Filter

The raw ingredients exist:

```text
total_liq_usd_5m
liq_imbalance_ratio
volume_ratio_60m
price_change_5m
price_change_15m
price_move_bucket
vwap metrics in statistical events
depth metrics
OI metrics
```

But there is no explicit exhaustion model yet.

Missing:

```text
exhaustion_score
exhaustion_state
exhaustion reasons
integration into final decision
```

### Relative Strength Filter

Available for normal scanner alerts, but not integrated into liquidation
decision outputs.

Missing:

```text
relative_strength_state in liquidation snapshot
relative_strength_value in liquidation snapshot
directional adjustment for LONG/SHORT confidence
```

## Missing

### Final Decision Output Contract

Planned output:

```text
signal
mode
confidence
edge_score
symbol
direction
entry_price
expected_window
sample_size
stats_mode
continuation_probability
mean_reversion_probability
median_return_60m
avg_max_adverse_60m
avg_max_favorable_60m
reason
risk_notes
```

Current output:

```text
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
```

Remaining possible additions:

```text
late_entry_penalty
dashboard performance summary
long-term minute snapshots
```

### LONG / SHORT Naming

Spec uses:

```text
LONG
SHORT
WATCH
```

Current code uses:

```text
LONG
SHORT
WATCH
```

The decision engine has been standardized on `LONG / SHORT / WATCH`.

### Late Entry Penalty

Not implemented.

Needed:

```text
compare current price to event_price
compare current move to historical median_return_60m
penalize if most expected move is already gone
```

### Long-Term Minute Snapshots

Current Redis minute history is short-term.

Event snapshots and outcomes are persisted, but there is no durable table for
all minute market features.

Missing optional table:

```text
minute_market_snapshots
```

Purpose:

```text
longer backtests
feature reconstruction
better historical model research
```

This is not required for MVP if event snapshots are complete, but it is useful
for improving the model later.

## Recommended Build Order

### Step 1. Standardize Decision Output

Update `liquidation_decision.py` to return the planned output shape.

Use:

```text
LONG
SHORT
WATCH
```

Include:

```text
mode
edge_score
entry_price
expected_window
sample_size
stats_mode
probabilities
risk metrics
risk_notes
```

### Step 2. Fix Similarity Matching

Update strict and broad matching to match `DECISION_ENGINE.md`.

Strict:

```text
symbol
direction
liq_size_bucket
liq_imbalance_bucket
price_move_bucket
volume_bucket
oi_bucket
```

Broad:

```text
direction
liq_size_bucket
liq_imbalance_bucket
price_move_bucket
volume_bucket
oi_bucket
market_cap_bucket
```

### Step 3. Add Risk/Reward Stats To Similarity Result

Add:

```text
edge_ratio
win_rate
expected_reward_risk
```

Use existing fields:

```text
median_return_60m
avg_max_adverse_60m
avg_max_favorable_60m
```

### Step 4. Add Exhaustion Score

Create explicit exhaustion fields:

```text
exhaustion_score
exhaustion_state
exhaustion_reasons
```

Use:

```text
total_liq_usd_5m
liq_imbalance_ratio
volume_ratio_60m
price_change_15m
price_move_bucket
open_interest_change_15m
depth_imbalance
```

### Step 5. Connect Relative Strength To Liquidation Decisions

Store or compute:

```text
relative_strength_value
relative_strength_state
```

Use it as a filter:

```text
LONG candidate + strong vs BTC -> confidence boost
SHORT candidate + weak vs BTC  -> confidence boost
opposite alignment             -> confidence penalty
```

### Step 6. Upgrade Burst-Level Decisioning

Either:

```text
Add snapshot bucket columns to liquidation_bursts
```

Or:

```text
Keep event-level decisioning as primary and use bursts only as trigger quality
```

Recommended MVP:

```text
Use liquidation_events as the primary decision model now.
Use liquidation_bursts as a stronger trigger/filter.
Upgrade full burst similarity later.
```

### Step 7. Run In Analytics Mode

Before any automated trading:

```text
emit decisions to dashboard/API
store every decision
track decision outcomes
compare predicted mode with actual outcome
```

Initial mode:

```text
WATCH-heavy
no auto-trading
```

## Practical MVP

The fastest useful MVP is:

```text
1. Keep current liquidation event snapshots.
2. Improve similarity matching.
3. Improve decision output.
4. Add risk/reward metrics.
5. Show LONG/SHORT/WATCH in dashboard.
6. Keep liquidation bursts as an additional confidence signal.
```

Do not block MVP on full burst-level similarity. The event-level path already
has enough structure to start producing explainable analytics.
