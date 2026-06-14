# Liquidation AI Upgrade Plan

## Progress Status

| Stage | Status | Notes |
|-------|--------|-------|
| Stage 1: DB Migrations | ✅ Complete | Tables exist, methods added |
| Stage 2: Burst Aggregator | ✅ Complete | `maybe_create_event()` + `maybe_create_burst()` |
| Stage 3: Retrospective Migrator | ✅ Complete | `LiquidationBurstMigrator` class |
| Stage 4: Normalized Snapshot | ⚠️ Partial | `_add_enriched_features()` added |
| Stage 5: Outcome Tracker | ✅ Complete | `LiquidationBurstOutcomeTracker` |
| Stage 6: Similarity Scoring | ✅ Complete | `LiquidationBurstStatsEngine.rebuild()` |
| Stage 7: Risk-Adjusted Decision | ✅ Complete | `decide_liquidation_signal()` |
| Stage 8: API Endpoints | ✅ Complete | All 3 endpoints working |

## Purpose

Upgrade the current liquidation statistical layer from single-print analysis to
a professional liquidation burst edge engine.

The goal is not to predict the market with a black-box model. The goal is to
build statistical memory of similar liquidation bursts, measure historical
outcomes, and return a risk-adjusted decision:

```text
BUY / SELL / WATCH
```

The production runtime remains:

```powershell
python -u main.py
```

Do not use `app.py` or `scanner.py` as production runners.

## Core Pipeline

```text
Raw liquidation prints
  -> Burst Aggregator
  -> Normalized Snapshot
  -> Outcome Tracker
  -> Similarity Scoring
  -> Risk-Adjusted Decision
  -> API / Dashboard
```

The primary analysis unit is `Liquidation Burst`, not a single liquidation
print.

## Non-Negotiable Invariants

- Keep `main.py` as the production orchestrator.
- Do not delete or reset `data/events.db`.
- Use idempotent SQLite migrations only.
- Keep Redis history lists aligned by symbol and index.
- Keep `hist:timestamp:{SYMBOL}` aligned with price, volume, high, and low.
- Store and compare timestamps as Unix epoch milliseconds.
- Use timestamp-aligned history for outcomes, not "last N rows".
- Keep liquidation alerts dashboard-only.
- Keep liquidation AI Telegram disabled by default.
- Keep Super Alerts, Liquidation Alerts, Liquidation AI, Statistical Events, and
  Signals separated in the dashboard.

## Current Relevant Files

```text
main.py
data_stream.py
storage.py
liquidation_alerts.py
liquidation_events.py
liquidation_decision.py
event_store.py
market_context.py
web_server.py
templates/index.html
config.py
test_liquidation_alerts.py
test_liquidation_events.py
test_liquidation_decision.py
test_event_store.py
```

## Stage 1: Database Audit And Migrations

### Objective

Prepare SQLite storage for liquidation bursts without losing existing runtime
data.

### Required Tables

Use existing tables if compatible. Extend with migrations if needed.

```text
raw_liquidation_prints
liquidation_bursts
liquidation_burst_outcomes
liquidation_burst_stats
```

If the current database already has `liquidation_events`,
`liquidation_outcomes`, or `liquidation_stats`, do not drop them. Either migrate
them forward or add new burst-specific tables.

### `raw_liquidation_prints`

Fields:

```text
id
symbol
ts_ms
position_side
direction
price
qty
usd_notional
source
created_at
```

### `liquidation_bursts`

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
decision
confidence
decision_basis
decision_reason
sample_size
created_at
```

### Snapshot Fields

Add nullable fields for normalized context:

```text
price_change_1m_pct
price_change_5m_pct
price_change_15m_pct
price_change_30m_pct
distance_from_15m_high_pct
distance_from_15m_low_pct
distance_from_60m_high_pct
distance_from_60m_low_pct
minute_volume
volume_ratio_5m
volume_ratio_15m
volume_ratio_60m
volume_zscore_rolling
liq_to_24h_volume_pct
liq_to_market_cap_pct
liq_zscore_rolling
atr_15m
atr_60m
price_move_atr_ratio
volatility_zscore
realized_volatility_15m
realized_volatility_60m
bid_depth
ask_depth
spread_pct
depth_imbalance
depth_drop_pct
btc_change_5m_pct
btc_change_15m_pct
btc_change_60m_pct
market_regime
funding_rate
funding_rate_zscore
next_funding_time_ms
open_interest
open_interest_change_5m_pct
open_interest_change_15m_pct
oi_price_regime
market_cap
cmc_rank
volume_24h
percent_change_24h
circulating_supply
market_cap_bucket
```

### `liquidation_burst_outcomes`

Fields:

```text
id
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
created_at
```

### `liquidation_burst_stats`

Fields:

```text
id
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
created_at
```

### TODO

- [ ] Inspect current `data/events.db` schema.
- [ ] Decide whether to extend existing liquidation tables or add burst tables.
- [ ] Add idempotent migration helpers in `event_store.py`.
- [ ] Add indexes for `symbol`, `direction`, `burst_start_ts_ms`, and outcome
      windows.
- [ ] Verify migration on a backup copy before touching the live database.
- [ ] Keep a fresh backup before applying migrations to `data/events.db`.
- [ ] Add migration checksum validation:
      `SUM(raw_liquidation_prints.usd_notional)` must equal
      `SUM(liquidation_bursts.total_liq_usd)` for the migrated scope.
- [ ] Add migration count validation:
      every migrated raw print must be assigned to exactly one burst or recorded
      in an explicit skipped/error report.

## Stage 2: Burst Aggregator

### Objective

Convert raw Bybit liquidation prints into clustered liquidation bursts.

### Aggregation Key

```text
symbol + direction
```

### Direction Mapping

Bybit field `S` is the liquidated position side:

```text
S=Buy   -> long liquidation
S=Sell  -> short liquidation
```

Confirmed event direction:

```text
short liquidation + price up   -> SHORT_SQUEEZE
long liquidation + price down  -> LONG_FLUSH
```

### Sliding Timeout Algorithm

Rules:

```text
open burst on first significant print
append prints with same symbol + direction
close burst if no new matching print arrives for 10-15 seconds
force close burst after 60 seconds max lifetime
```

Recommended initial config:

```text
LIQUIDATION_BURST_ENABLED=true
LIQUIDATION_BURST_IDLE_TIMEOUT_SECONDS=15
LIQUIDATION_BURST_MAX_LIFETIME_SECONDS=60
LIQUIDATION_BURST_COOLDOWN_SECONDS=60
LIQUIDATION_BURST_MIN_TOTAL_USD=10000
LIQUIDATION_BURST_STORE_RAW_PRINTS=true
```

### Burst Calculations

For each closed burst calculate:

```text
total_liq_usd
event_count
max_single_liq_usd
vwap_liq_price
price_at_start
price_at_end
price_change_during_burst_pct
duration_ms
```

### TODO

- [ ] Add burst aggregator class, preferably in `liquidation_events.py` or a new
      focused module if the file becomes too large.
- [ ] Store raw prints before aggregation when
      `LIQUIDATION_BURST_STORE_RAW_PRINTS=true`.
- [ ] Flush closed bursts into SQLite.
- [ ] Handle app shutdown by closing active bursts.
- [ ] Add cooldown or de-duplication so a closed burst is not saved twice.
- [ ] Add same-symbol correlation guard: if a second burst appears immediately
      after max lifetime while liquidation flow is still active, mark it as
      linked to the previous burst or exclude it from independent similarity
      samples.
- [ ] Add unit tests for idle timeout, max lifetime, VWAP, and same-symbol
      direction separation.

## Stage 3: Retrospective Migrator

### Objective

Reuse existing single liquidation rows by rebuilding historical bursts.

### Requirements

- Use the same sliding timeout logic as live aggregation.
- Preserve original rows.
- Mark migrated bursts with `source='migration'` or equivalent metadata.
- Make the migrator idempotent.
- Run first on a copied database.

### TODO

- [ ] Add a migration script or admin function for historical liquidation rows.
- [ ] Read old events ordered by `symbol`, `direction`, and timestamp.
- [ ] Rebuild bursts with the same idle timeout and max lifetime.
- [ ] Link old event ids to burst ids if a mapping table is needed.
- [ ] Validate counts before and after migration.
- [ ] Validate checksums:
      migrated raw `SUM(usd_notional)` equals migrated burst
      `SUM(total_liq_usd)`.
- [ ] Validate that no raw print is assigned to more than one burst.
- [ ] Produce a migration report: raw rows, burst rows, skipped rows, errors.

## Stage 4: Normalized Snapshot Builder

### Objective

Enrich every closed burst with normalized market context.

### Data Sources

```text
Redis realtime:{SYMBOL}
Redis hist:timestamp:{SYMBOL}
Redis hist:price:{SYMBOL}
Redis hist:high:{SYMBOL}
Redis hist:low:{SYMBOL}
Redis hist:vol:{SYMBOL}
Redis liq:events:{SYMBOL}
BTC history context
Bybit funding rate
Bybit open interest
CoinMarketCap context when enabled
```

### Required Quality Gate

Before snapshot creation:

```text
context["quality"]["is_usable"] == true
history timestamps are fresh
history timestamps are monotonic
history lists are aligned
event price exists
last_update is fresh
```

Bad context must result in skipped or incomplete snapshot status, not a trading
decision.

### Normalized Features

Liquidity:

```text
liq_to_24h_volume_pct
liq_to_market_cap_pct
liq_zscore_rolling
```

Volume:

```text
volume_zscore_rolling
volume_ratio_5m
volume_ratio_15m
volume_ratio_60m
```

Volatility:

```text
atr_15m
atr_60m
price_move_atr_ratio
volatility_zscore
realized_volatility_15m
realized_volatility_60m
```

Rolling z-score windows:

```text
LIQ_ZSCORE_WINDOW_HOURS=24
LIQ_ZSCORE_LONG_WINDOW_HOURS=168
VOLUME_ZSCORE_WINDOW_HOURS=24
VOLUME_ZSCORE_LONG_WINDOW_HOURS=168
VOLATILITY_ZSCORE_WINDOW_HOURS=24
```

Use the 24h window as the default current-market anomaly score. Keep the 168h
weekly window available for market regimes where liquidity has strong weekday
or weekend seasonality.

Market microstructure:

```text
funding_rate
funding_rate_zscore
open_interest
open_interest_change_5m_pct
open_interest_change_15m_pct
oi_price_regime
spread_pct
depth_imbalance
depth_drop_pct
```

`spread_pct` is mandatory for risk evaluation. If spread expands abnormally
during a burst, VWAP and edge ratio can become unreliable because the theoretical
entry price may not be executable without large slippage.

BTC and market regime:

```text
btc_change_5m_pct
btc_change_15m_pct
btc_change_60m_pct
market_regime
```

### OI Price Regime

```text
price up + OI down   -> SHORT_COVERING
price up + OI up     -> LONG_BUILDUP
price down + OI down -> LONG_FLUSH
price down + OI up   -> SHORT_BUILDUP
otherwise            -> UNKNOWN
```

### TODO

- [ ] Add reusable feature calculations for ATR, realized volatility, z-score,
      spread, and depth imbalance.
- [ ] Implement both 24h and 168h z-score windows for liquidation and volume
      anomalies.
- [ ] Add funding rate fetch/cache.
- [ ] Add open interest change calculation.
- [ ] Add BTC regime calculation.
- [ ] Store partial snapshots with status when optional data is missing.
- [ ] Add tests for all normalized feature calculations.

## Stage 5: Outcome Tracker

### Objective

Measure what happened after each burst using timestamp-aligned history.

### Outcome Windows

```text
5m
15m
30m
60m
120m
```

### Metrics

```text
return_pct
mfe_pct
mae_pct
time_to_peak_ms
time_to_trough_ms
efficiency_ratio
outcome_type
```

### Outcome Direction Rules

For `SHORT_SQUEEZE`:

```text
price continues up -> CONTINUATION
price reverses down -> MEAN_REVERSION
otherwise -> NEUTRAL
```

For `LONG_FLUSH`:

```text
price continues down -> CONTINUATION
price reverses up -> MEAN_REVERSION
otherwise -> NEUTRAL
```

### Efficiency Ratio

```text
efficiency_ratio = abs(return_pct) / max(abs(mae_pct), epsilon)
```

Use a small epsilon to avoid division by zero.

### TODO

- [ ] Update outcome tracker to support burst ids.
- [ ] Use `hist:timestamp:{SYMBOL}` to select post-burst windows.
- [ ] Calculate MFE and MAE from intra-window high/low path if available.
- [ ] Fall back to price path only if high/low data is missing.
- [ ] Store one row per burst per window.
- [ ] Add tests proving outcomes are timestamp-based, not last-N based.

## Stage 6: Similarity Scoring

### Objective

Find historically similar bursts using weighted similarity rather than only
hard buckets.

### Weight Priorities

```text
direction             high
liq_zscore_rolling    high
volume_zscore_rolling medium/high
oi_price_regime       medium
market_regime         medium
volatility_zscore     medium
price_move_atr_ratio  medium
market_cap_bucket     low/medium
symbol exact match    low bonus
```

### Behavior

- Prefer exact direction matches.
- Treat symbol match as a bonus, not a hard requirement.
- Expand search smoothly when strict matches are too sparse.
- Return `basis`, `sample_size`, score distribution, and selected event ids.

### Minimum Samples

Initial values:

```text
LIQUIDATION_AI_MIN_SAMPLE_SIZE=20
LIQUIDATION_AI_TARGET_SAMPLE_SIZE=50
```

If there are fewer than the minimum useful matches, the decision must be
`WATCH`.

### TODO

- [ ] Implement weighted similarity scoring.
- [ ] Normalize numeric feature distances before scoring.
- [ ] Add strict direction filtering.
- [ ] Add configurable weights in `config.py`.
- [ ] Return selected similar event ids for dashboard drilldown.
- [ ] Add tests for score ordering and low-sample behavior.

## Stage 7: Risk-Adjusted Decision Engine

### Objective

Return `BUY`, `SELL`, or `WATCH` from historical outcomes and current market
health.

### Required Statistics

For the target window:

```text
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
```

### Edge Ratio

```text
edge_ratio = avg_return_pct / abs(avg_mae_pct)
```

If the direction being evaluated expects negative return, use the absolute
expected return:

```text
edge_ratio = abs(avg_return_pct) / abs(avg_mae_pct)
```

### Risk Filters

Return `WATCH` when any hard filter fails:

```text
sample_size < minimum
win_rate < threshold
edge_ratio < 1.0
spread_pct > max_spread
depth below minimum
depth_drop_pct exceeds threshold
data quality is bad
```

Also return `WATCH` or exclude samples when:

```text
historical similar burst is marked as correlated child of a previous burst
current burst spread is abnormal versus rolling spread baseline
VWAP-to-executable-price risk is too high
```

Downgrade confidence when:

```text
std_return_pct is too high
sample_size is barely above minimum
avg_mae_pct is large versus expected return
current market regime conflicts with historical edge
```

Initial config:

```text
LIQUIDATION_AI_WIN_RATE_THRESHOLD=60
LIQUIDATION_AI_STRONG_WIN_RATE_THRESHOLD=65
LIQUIDATION_AI_EDGE_RATIO_MIN=1.0
LIQUIDATION_AI_EDGE_RATIO_STRONG=1.5
LIQUIDATION_AI_MAX_SPREAD_PCT=0.25
LIQUIDATION_AI_SPREAD_ZSCORE_MAX=3.0
LIQUIDATION_AI_MAX_DEPTH_DROP_PCT=50
LIQUIDATION_AI_TELEGRAM_ENABLED=false
```

### Decision Mapping

```text
SHORT_SQUEEZE continuation   -> BUY
SHORT_SQUEEZE mean reversion -> SELL
LONG_FLUSH continuation      -> SELL
LONG_FLUSH mean reversion    -> BUY
otherwise                    -> WATCH
```

### Decision Payload

```json
{
  "decision": "BUY",
  "confidence": "HIGH",
  "basis": "weighted_similarity",
  "sample_size": 87,
  "target_window_minutes": 30,
  "win_rate": 72.4,
  "continuation_probability": 70.1,
  "mean_reversion_probability": 18.3,
  "neutral_probability": 11.6,
  "avg_return_pct": 1.4,
  "median_return_pct": 0.9,
  "std_return_pct": 0.8,
  "avg_mfe_pct": 2.8,
  "avg_mae_pct": -0.7,
  "edge_ratio": 2.0,
  "reason": "SHORT_SQUEEZE continuation edge with acceptable adverse path",
  "warnings": []
}
```

### TODO

- [ ] Extend `liquidation_decision.py` for burst decisions.
- [ ] Calculate edge ratio and profit factor.
- [ ] Add hard WATCH filters.
- [ ] Add confidence downgrade logic.
- [ ] Include reason and warning strings in every decision.
- [ ] Add tests for BUY, SELL, WATCH, low sample, bad edge ratio, and wide
      spread.

## Stage 8: API

### Objective

Expose recent bursts, burst details, similar events, outcomes, and stats.

### Endpoints

```text
GET /api/liquidation-bursts/recent?limit=100
GET /api/liquidation-burst/{id}
GET /api/liquidation-burst/{id}/similar
GET /api/liquidation-burst-stats?limit=500
```

Keep the existing endpoint compatible if already used:

```text
GET /api/liquidation-events/recent
```

It may return burst-backed events or preserve legacy behavior with a clear
compatibility layer.

### TODO

- [ ] Add event-store read methods for bursts and outcomes.
- [ ] Add API endpoints in `web_server.py`.
- [ ] Include decision payload, warnings, outcomes, and selected similar ids.
- [ ] Cap response sizes.
- [ ] Add defensive handling for old DBs before migration.

## Stage 9: Dashboard

### Objective

Add an explainable `Liquidation AI` view that shows both the decision and the
statistical evidence behind it.

### Required Card Fields

```text
symbol
direction
decision
confidence
sample_size
total_liq_usd
liq_zscore_rolling
volume_zscore_rolling
price_move_atr_ratio
oi_price_regime
funding_rate
win_rate
edge_ratio
avg_return_pct
avg_mae_pct
target_window_minutes
warnings
reason
```

### Visuals

```text
Z-score heatmap
MFE/MAE distribution
Expectancy path for similar events
Risk warnings
Details section for technical fields
```

### UI Rules

- Keep `Liquidation AI` separate from `Liquidation Alerts`.
- Do not let normal scanner signals dominate the first screen.
- Put technical metrics behind `Details` unless they are needed for fast
  trading interpretation.
- Make risk warnings visible.

### TODO

- [ ] Add or update the `Liquidation AI` dashboard section.
- [ ] Add z-score heatmap UI.
- [ ] Add simple MFE/MAE distribution visualization.
- [ ] Add average expectancy path visualization.
- [ ] Add drilldown for similar events.
- [ ] Keep layout responsive and avoid text overlap.

## Stage 10: Tests And Verification

### Unit Tests

Add or extend:

```text
test_liquidation_events.py
test_liquidation_decision.py
test_event_store.py
test_data_quality.py
```

Required test cases:

```text
burst opens on first significant print
burst appends matching prints inside idle timeout
burst closes after idle timeout
burst force-closes after max lifetime
different directions do not merge
different symbols do not merge
VWAP calculation is correct
old liquidation rows migrate into bursts
migration checksum preserves liquidation notional
every migrated raw print maps to one burst or a skipped/error report
correlated child bursts are not treated as independent samples
MFE/MAE uses timestamp-aligned history
low sample returns WATCH
bad edge ratio returns WATCH
wide spread returns WATCH
abnormal spread z-score returns WATCH
SHORT_SQUEEZE continuation maps to BUY
SHORT_SQUEEZE mean reversion maps to SELL
LONG_FLUSH continuation maps to SELL
LONG_FLUSH mean reversion maps to BUY
high std return downgrades confidence
bad data quality prevents a decision
```

### Verification Commands

```powershell
python -m unittest test_liquidation_alerts.py test_liquidation_events.py test_liquidation_decision.py test_event_store.py
python -m unittest test_storage.py test_history_loader.py test_data_quality.py
python -m py_compile liquidation_events.py liquidation_decision.py event_store.py main.py web_server.py config.py
```

Runtime checks:

```powershell
Invoke-RestMethod -Uri http://127.0.0.1:8000/health -TimeoutSec 5
Invoke-RestMethod -Uri http://127.0.0.1:8000/api/health-report -TimeoutSec 10
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/liquidation-bursts/recent?limit=10"
```

Redis checks:

```powershell
redis-cli LLEN hist:timestamp:XRPUSDT
redis-cli LLEN hist:price:XRPUSDT
redis-cli LRANGE hist:timestamp:XRPUSDT -5 -1
redis-cli HGETALL realtime:XRPUSDT
```

## Recommended Implementation Order

1. Back up `data/events.db`.
2. Audit existing SQLite schema.
3. Add idempotent migrations.
4. Add raw print persistence.
5. Implement live burst aggregator.
6. Add burst cooldown and correlated-child marking.
7. Add retrospective migrator with checksum validation.
8. Add normalized snapshot calculations.
9. Add 24h and 168h z-score calculations.
10. Add burst outcome tracking.
11. Add weighted similarity scoring.
12. Add risk-adjusted decision engine.
13. Add API endpoints.
14. Add dashboard visual explanation.
15. Run full unit tests and py_compile.
16. Run the app for at least one scan cycle and verify Redis/data-quality health.

## Definition Of Done

- [ ] Liquidation prints are aggregated into bursts.
- [ ] Burst rows are stored in SQLite without deleting old data.
- [ ] Existing liquidation history can be migrated into burst format.
- [ ] Migration validates notional checksum and raw-print assignment counts.
- [ ] Every usable burst has normalized z-score and volatility features.
- [ ] Z-score calculations support 24h and 168h rolling windows.
- [ ] Every completed burst has 5m, 15m, 30m, 60m, and 120m outcomes.
- [ ] MFE and MAE are calculated from timestamp-aligned post-event history.
- [ ] Similarity search ranks historical bursts by weighted feature similarity.
- [ ] Correlated child bursts are not counted as independent historical samples.
- [ ] Decision engine returns `BUY`, `SELL`, or `WATCH`.
- [ ] Low sample size always returns `WATCH`.
- [ ] Bad edge ratio always returns `WATCH`.
- [ ] Wide spread or weak depth returns `WATCH`.
- [ ] Abnormal spread expansion returns `WATCH`.
- [ ] Decision payload includes reason and warnings.
- [ ] Dashboard shows Liquidation AI separately from Liquidation Alerts.
- [ ] Tests cover aggregation, migration, outcomes, similarity, and decisions.
- [ ] `data/events.db` is preserved.
