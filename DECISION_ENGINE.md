# Decision Engine

This document defines the trading decision logic for the scanner.

The goal is not to turn every alert into a trade. The goal is to treat market
events as structured evidence, compare them with historical outcomes, and return
one of three decisions:

```text
LONG
SHORT
WATCH
```

Default decision is always:

```text
WATCH
```

## Core Principle

The scanner should not trade from a single raw signal.

Decision flow:

```text
event -> market snapshot -> similar historical events -> outcome probabilities -> decision
```

An event becomes tradable only when historical data shows a clear edge with
enough sample size and acceptable risk.

## Primary Strategy

The first strategy to build is:

```text
Liquidation Burst + Exhaustion + Historical Outcomes
```

Current implementation note:

```text
The production decision path currently uses liquidation_events as the primary
statistical model. Liquidation bursts are collected and tracked, but full
burst-level decisioning is still secondary.
```

Meaning:

```text
1. Detect a large liquidation burst.
2. Classify the event as SHORT_SQUEEZE or LONG_FLUSH.
3. Capture the market context at event time.
4. Search for similar historical events.
5. Check whether similar events usually continued or reverted.
6. Return LONG, SHORT, or WATCH.
```

## Event Types

### SHORT_SQUEEZE

Short positions are being liquidated while price is moving up.

Possible interpretations:

```text
Continuation:
forced short buying causes more upside

Mean reversion:
the move is a final short squeeze and price fades back down
```

### LONG_FLUSH

Long positions are being liquidated while price is moving down.

Possible interpretations:

```text
Continuation:
forced long selling causes more downside

Mean reversion:
the move is capitulation and price bounces
```

## Decision Matrix

```text
SHORT_SQUEEZE + continuation   -> LONG
SHORT_SQUEEZE + mean reversion -> SHORT

LONG_FLUSH + continuation      -> SHORT
LONG_FLUSH + mean reversion    -> LONG
```

If neither continuation nor mean reversion has a strong edge:

```text
WATCH
```

## Required Snapshot Data

Each decision event should include:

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

## Similarity Search

The engine should search historical outcomes in two stages.

### Strict Match

Use strict match first:

```text
same symbol
same direction
same liq_size_bucket
same liq_imbalance_bucket
same price_move_bucket
same volume_bucket
same oi_bucket
```

Strict match has the highest confidence, but may often have too few samples.

### Broad Match

If strict match has too few samples, use broad match:

```text
same direction
same liq_size_bucket
same liq_imbalance_bucket
same price_move_bucket
same volume_bucket
same oi_bucket
same market_cap_bucket
```

Broad match can produce a decision, but confidence should be lower than strict
match.

### No Match

If both strict and broad matches have too few samples:

```text
WATCH
```

## Minimum Statistical Requirements

Initial recommended thresholds:

```text
minimum sample size: 20
strong probability threshold: 65%
minimum confidence: MEDIUM
```

The engine should not produce LONG or SHORT when:

```text
sample_size < 20
continuation_probability and mean_reversion_probability are close
avg adverse move is too large versus expected return
data quality is poor
current price has already moved too far after the event
```

## Outcome Windows

The engine should evaluate outcomes on:

```text
5m
15m
30m
60m
120m
```

For initial trading decisions, prefer:

```text
15m
60m
```

Reason:

```text
5m can be noisy
120m can be too delayed for short-term liquidation events
15m and 60m are practical decision windows
```

## Probability Metrics

The historical comparison should return:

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
avg_max_adverse_60m
avg_max_favorable_60m
bias
confidence
stats_mode
win_rate
edge_ratio
expected_reward_risk
```

The engine should prefer median return over average return when judging expected
move, because liquidation outcomes can contain extreme outliers.

## Edge Score

The final score should combine probability, expected return, risk, and sample
confidence.

Conceptual formula:

```text
edge_score =
probability_edge
+ expected_return_quality
+ risk_reward_quality
+ sample_confidence
- data_quality_penalty
- late_entry_penalty
```

Where:

```text
probability_edge = max(continuation_probability, mean_reversion_probability) - 50
```

```text
expected_return_quality = abs(median_return_60m)
```

```text
risk_reward_quality = avg_max_favorable_60m / abs(avg_max_adverse_60m)
```

```text
sample_confidence = function of sample_size and stats_mode
```

```text
late_entry_penalty = penalty when current price already captured most of the expected move
```

## Exhaustion Filter

Exhaustion means the market may have reached the end of a forced move.

Useful signs:

```text
very large total_liq_usd_5m
very high liq_imbalance_ratio
very high volume_ratio_60m
large price_change_15m
price far from VWAP
large price_move_bucket
OI falling during a flush or squeeze
```

Potential decisions:

```text
SHORT_SQUEEZE + exhaustion + mean reversion history -> SHORT
LONG_FLUSH + exhaustion + mean reversion history    -> LONG
```

Exhaustion should not force a trade by itself. It should increase confidence
only when historical outcomes agree.

## Relative Strength Filter

Relative strength compares the symbol against BTC.

Interpretation:

```text
symbol return - BTC return > 0 -> symbol is stronger than BTC
symbol return - BTC return < 0 -> symbol is weaker than BTC
```

Use it as a directional filter:

```text
stronger than BTC on high volume -> long setups are preferred
weaker than BTC on high volume   -> short setups are preferred
```

Examples:

```text
SHORT_SQUEEZE + continuation + strong vs BTC -> stronger LONG candidate
LONG_FLUSH + continuation + weak vs BTC      -> stronger SHORT candidate
```

Relative strength should not create trades alone. It should confirm or weaken a
decision from the historical liquidation model.

## Order Book Filter

Use order book depth to judge whether the move has room to continue or may be
absorbed.

Useful fields:

```text
bid_depth
ask_depth
depth_imbalance
volume_depth_ratio
```

Interpretation:

```text
price moving up + low ask_depth + high volume_depth_ratio
```

Potential continuation upward.

```text
price moving down + low bid_depth + high volume_depth_ratio
```

Potential continuation downward.

```text
price moving up + strong ask_depth
```

Possible absorption or resistance.

```text
price moving down + strong bid_depth
```

Possible absorption or support.

## Risk Rules

The engine should reject trades when risk is not acceptable.

Reject LONG or SHORT if:

```text
avg_max_adverse_60m is larger than expected median return
risk/reward is below the configured threshold
sample size is too small
confidence is LOW
data quality is not usable
current price is stale
history is gapped or stale
order book depth is missing
```

Initial recommended risk rule:

```text
abs(median_return_60m) should be greater than abs(avg_max_adverse_60m)
```

Better rule after more data:

```text
expected reward / expected risk >= 1.5
```

## Decision Output

The decision engine should output a structured result:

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
exhaustion_score
exhaustion_state
relative_strength_value
relative_strength_state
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

## Persisted Decisions

Every liquidation decision is persisted in SQLite:

```text
liquidation_decisions
```

Stored fields include:

```text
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

`WATCH` decisions are stored as completed immediately. `LONG` and `SHORT`
decisions remain pending until their outcome windows are evaluated.

## Decision Outcomes

Trade decision outcomes are persisted separately:

```text
liquidation_decision_outcomes
```

Outcome windows:

```text
5m
15m
30m
60m
120m
```

Stored fields:

```text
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

`price_return_pct` is the raw price move. `return_pct` is trade-normalized:

```text
LONG:  rising price is positive
SHORT: falling price is positive
```

Outcome types:

```text
WIN
LOSS
FLAT
```

## Decision Performance Stats

Aggregated performance stats are cached in:

```text
liquidation_decision_stats
```

The current grouping dimensions are:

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

Each group is tracked per outcome window and includes:

```text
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
```

The purpose is to measure which decision filters actually work before any
automation is considered.

## Example Decisions

### Long After Capitulation

```text
event: LONG_FLUSH
mode: MEAN_REVERSION
signal: LONG
confidence: HIGH
reason:
similar historical long flushes usually bounced within 60m
```

### Short After Final Squeeze

```text
event: SHORT_SQUEEZE
mode: MEAN_REVERSION
signal: SHORT
confidence: HIGH
reason:
similar short squeezes usually faded after extreme liquidation imbalance
```

### Long Continuation

```text
event: SHORT_SQUEEZE
mode: CONTINUATION
signal: LONG
confidence: MEDIUM
reason:
similar squeezes continued upward and symbol is strong versus BTC
```

### Watch

```text
event: LONG_FLUSH
mode: NO_EDGE
signal: WATCH
confidence: LOW
reason:
continuation probability and mean reversion probability are too close
```

## Build Order

Current implementation status:

```text
Done:
1. Event snapshots and historical outcomes.
2. Strict/broad similarity lookup.
3. LONG/SHORT/WATCH decision output.
4. Risk/reward fields and edge_score.
5. Exhaustion and relative strength fields.
6. Persisted decisions.
7. Decision outcome tracking.
8. Decision performance stats.

Next:
1. Use accumulated performance stats to tune thresholds.
2. Add a compact dashboard block for decision performance.
3. Continue collecting more history before any automation.
```

## Non-Goals

The first version should not:

```text
auto-trade
force a signal without history
trade every liquidation
optimize on tiny samples
ignore data quality
ignore adverse excursion
```

The first reliable version should be an analytics engine that explains:

```text
what happened
what similar events did historically
whether there is enough edge to act
```
