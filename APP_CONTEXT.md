# Bybit Scanner App Context

## Current Purpose

This app is a real-time Bybit spot market scanner. It streams ticker, trade, and
orderbook data, stores live state and rolling market history in Redis, computes
minute-based alerts, detects independent super alerts, persists statistical
events to SQLite, evaluates liquidation decisions, tracks decision outcomes,
aggregates decision performance stats, records BTC impulse alt-rotation
research data, and serves a live FastAPI dashboard.

## Runtime Entry Point

Use:

```powershell
python -u main.py
```

Dashboard:

```text
http://localhost:8020
```

The FastAPI port is controlled by `WEB_PORT`; the default in `config.py` is
`8020`.

Do not use `app.py` or `scanner.py` as production runners. They are older paths.

`main.py` starts:

- historical OHLCV loader;
- Bybit spot WebSocket streamer;
- FastAPI dashboard server;
- scanner loop;
- super alert detector;
- statistical event detector/outcome tracker;
- BTC impulse alt-rotation detector/outcome tracker;
- liquidation decision detector/outcome tracker/performance stats;
- Telegram worker;
- signal confirmation worker.

## Main Files

```text
main.py                 orchestrator, scan loop, alert publishing, Telegram queue
data_stream.py          Bybit spot WebSocket ingestion
storage.py              Redis realtime/history writes and context reads
history_loader.py       startup OHLCV loader
analytics.py            z-score, squeeze, relative strength
data_quality.py         shared realtime/history quality checks
liquidation_alerts.py   5m liquidation pressure detector
liquidation_events.py   liquidation statistical event snapshots/outcomes/decision outcomes
liquidation_decision.py liquidation LONG/SHORT/WATCH probability logic
market_context.py       CoinMarketCap context fetch/cache
relative_strength.py    Alt Leaders vs BTC ranking
btc_impulse_strategy.py BTC impulse alt-rotation event/outcome tracker
super_alerts.py         independent price-move super alert layer
statistical_events.py   impulse event detector, outcome tracker, stats engine
event_store.py          SQLite event/outcome/stats persistence
web_server.py           FastAPI dashboard, APIs, Redis Pub/Sub fanout
templates/index.html    dashboard UI
config.py               symbols, Redis, Telegram, thresholds, logging
```

## Data Flow

```text
Bybit spot WS
  -> data_stream.py
  -> storage.py
  -> Redis realtime/history
  -> main.py scan loop
  -> Redis Pub/Sub scanner_alerts
  -> web_server.py
  -> browser dashboard

super alerts
  -> signal_analytics
  -> dashboard Super Alerts
  -> Telegram queue
  -> Telegram Bot API

statistical events
  -> event_store.py
  -> data/events.db
  -> /api/events/recent and /api/stats
  -> dashboard Statistical Events

liquidation alerts
  -> Bybit linear WS allLiquidation.{SYMBOL}
  -> storage.py Redis liq:events:{SYMBOL}
  -> liquidation_alerts.py
  -> scanner_alerts / signal_analytics
  -> dashboard Liquidation Alerts

liquidation statistical AI
  -> Bybit liquidation context + Redis market context
  -> optional CoinMarketCap context cache
  -> liquidation_events.py full snapshot
  -> event_store.py SQLite liquidation tables
  -> liquidation_decision.py probability decision
  -> event_store.py liquidation_decisions
  -> liquidation_events.py decision outcome tracker
  -> event_store.py liquidation_decision_outcomes / liquidation_decision_stats
  -> /api/liquidation-events/recent
  -> /api/liquidation-decisions/recent
  -> /api/liquidation-decision/{decision_id}/outcomes
  -> /api/liquidation-decision-stats
  -> /api/liquidation-bursts/recent
  -> /api/liquidation-burst/{burst_id}
  -> /api/liquidation-burst-stats
  -> /api/liquidation-stats

health
  -> /health and /api/health-report
  -> dashboard health report

Alt Leaders vs BTC
  -> relative_strength.py
  -> /api/relative-strength
  -> /relative-strength and /alts-vs-btc

BTC impulse alt rotation
  -> btc_impulse_strategy.py
  -> event_store.py SQLite btc_impulse_* tables
  -> /api/btc-impulse-events/recent
```

## Redis Schema

Realtime hash:

```text
realtime:{SYMBOL}
```

Expected fields:

```text
last_price              float
last_update             epoch milliseconds
minute_vol              float, reset after each rollover
total_cvd               float, cumulative trade delta
bid_depth               float, 0.5% bid-side depth
ask_depth               float, 0.5% ask-side depth
open_interest           float, schema-ready
open_interest_update    epoch milliseconds
```

Rolling history lists:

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

Expected:

- max length from `HISTORY_LIMIT_MINUTES`, currently `360`;
- newest values are at list tail;
- live rollover writes all lists together in `RedisStorage.rollover_minute`;
- `hist:timestamp:{SYMBOL}` must stay aligned with price/volume lists;
- startup `HistoryLoader` fills timestamps from Bybit OHLCV.

Health keys:

```text
health:heartbeat:Engine
health:heartbeat:Streamer
system:metrics
```

Streams/channels:

```text
scanner_alerts       Pub/Sub for dashboard alerts
telegram_alerts      Stream and Pub/Sub for Telegram mirror events
signal_analytics     Stream for dashboard hydration
statistical_events   Pub/Sub for live statistical event cards
```

Redis Pub/Sub is not durable.

## Liquidation AI Statistical Agent

Purpose:

- detect high-value liquidation events;
- store the full market snapshot at event time;
- complete outcomes after `5m`, `15m`, `30m`, `60m`, and `120m`;
- compare new events against historical similar events;
- return `LONG`, `SHORT`, or `WATCH` with confidence;
- store every decision;
- complete decision outcomes after `5m`, `15m`, `30m`, `60m`, and `120m`;
- aggregate decision performance stats.

Primary SQLite tables:

```text
liquidation_events
liquidation_event_outcomes
liquidation_event_stats_cache
liquidation_decisions
liquidation_decision_outcomes
liquidation_decision_stats
```

Snapshot fields include liquidation side/direction, liquidation USD, price
change, volume ratio, orderbook depth, depth imbalance, open interest fields
when available, and optional CoinMarketCap context:

```text
market_cap
cmc_rank
volume_24h
percent_change_24h
circulating_supply
market_cap_bucket
exhaustion_score
exhaustion_state
exhaustion_reasons
relative_strength_value
relative_strength_state
```

Similarity search:

```text
strict: same symbol + direction + liquidation/imbalance/price/volume/OI buckets
broad:  same direction + liquidation/imbalance/price/volume/OI buckets + market cap bucket
```

Decision mapping:

```text
SHORT_SQUEEZE continuation      -> LONG
LONG_FLUSH continuation         -> SHORT
SHORT_SQUEEZE mean reversion    -> SHORT
LONG_FLUSH mean reversion       -> LONG
otherwise                       -> WATCH
```

Key config:

```text
LIQUIDATION_MIN_TOTAL_USD=10000
LIQUIDATION_DECISION_WINDOW_MINUTES=60
LIQUIDATION_AI_CONTINUATION_THRESHOLD=65
LIQUIDATION_AI_MEAN_REVERSION_THRESHOLD=65
LIQUIDATION_AI_TELEGRAM_ENABLED=false
CMC_CONTEXT_ENABLED=true
CMC_CONTEXT_TTL_SECONDS=300
CMC_API_KEY=
```

## Data Quality

`storage.py::get_context` attaches a shared quality snapshot:

```text
context["quality"]
```

Fields include:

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

Hard skip reasons include:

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

Normal scoring, super alerts, and statistical event detection use this shared
quality report before evaluating signals. Normal scoring additionally requires
orderbook depth before applying the wash trading filter.

Current behavior:

- `is_usable` is based on the recent working tail of timestamp history, not the
  whole 360-minute Redis history. Old gaps after downtime should not block the
  scanner once fresh aligned data has resumed.
- The timestamp gap tolerance is `150_000 ms`. The scan loop can take more than
  a few seconds across 100 symbols, so the runtime should not require perfect
  60-second spacing.
- `/api/health-report` exposes `data_quality.usable_symbols`,
  `data_quality.usable_ratio`, and aggregated `data_quality.skip_reasons`.
- A healthy 100-symbol runtime should normally show `fresh_symbols=100` and
  `data_quality.usable_symbols=100`.
- The current symbol list contains `TONUSDT`; if Bybit rejects that symbol, the
  health report can show `99/100` until the symbol is removed or replaced.

## Normal Scoring Alerts

`main.py::scan_symbol`:

1. Reads Redis context.
2. Applies wash trading filter:

```python
volume / (bid_depth + ask_depth) <= WASH_TRADING_RATIO
```

3. Calculates:
   - volume z-score;
   - Bollinger squeeze;
   - relative strength versus BTC.
4. Builds score from `SCORING_WEIGHTS`.
5. Publishes alert if `score > 0`.

Absorption is currently disabled in normal scoring because the previous
implementation did not have a real CVD history window. It should stay out of
active scoring until CVD history is available and validated.

Normal scoring alerts go to:

```text
scanner_alerts
signal_analytics
dashboard Signals section
signal confirmation queue
```

Normal scoring alerts do not go to Telegram.

## Liquidation Alerts

Liquidation alerts are a separate dashboard-only pressure layer.

Source:

```text
Bybit linear WebSocket allLiquidation.{SYMBOL}
```

Bybit `S` is treated as the liquidated position side:

```text
S=Buy   -> long liquidation
S=Sell  -> short liquidation
```

Storage:

```text
liq:events:{SYMBOL}
```

Each event stores timestamp, position side, price, quantity, and USD notional.
Retention is controlled by `LIQUIDATION_RETENTION_MINUTES`, default `10`.

Default config:

```text
LIQUIDATION_ALERT_ENABLED=true
LIQUIDATION_STREAM_ENABLED=true
LIQUIDATION_WINDOW_MINUTES=5
LIQUIDATION_IMBALANCE_RATIO=3
LIQUIDATION_MIN_TOTAL_USD=10000
LIQUIDATION_MIN_PRICE_CHANGE_PCT=1
LIQUIDATION_COOLDOWN_MINUTES=15
TELEGRAM_ALERTS_ENABLED=false
```

BULLISH rule:

```text
short_liq_usd > long_liq_usd * ratio
AND price_change_5m_pct > 0
AND total_liq_usd >= minimum
AND abs(price_change_5m_pct) >= minimum
AND cooldown allows symbol/status
```

BEARISH rule:

```text
long_liq_usd > short_liq_usd * ratio
AND price_change_5m_pct < 0
AND total_liq_usd >= minimum
AND abs(price_change_5m_pct) >= minimum
AND cooldown allows symbol/status
```

Liquidation alerts publish to:

```text
scanner_alerts
signal_analytics
dashboard Liquidation Alerts section
```

They do not go to Telegram.

## Super Alerts

Super alerts are independent from the scoring engine.

Default config:

```text
SUPER_ALERT_ENABLED=true
SUPER_ALERT_CHANGE_PCT=5
SUPER_ALERT_WINDOW_MINUTES=15
SUPER_ALERT_COOLDOWN_MINUTES=30
SUPER_ALERT_VOLUME_RATIO_MIN=1.5
SUPER_ALERT_WARMUP_CYCLES=2
```

Rule:

```text
large price move from recent window low/high
AND 60m volume ratio >= configured minimum
AND hist:timestamp window is fresh, monotonic, and not gapped
AND Redis cooldown allows symbol/direction
```

Cooldown key:

```text
super_alert:last:{SYMBOL}:{direction}
```

Payload fields include:

```text
type=super_alert
symbol
direction=up|down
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

Super alerts go to:

```text
scanner_alerts
signal_analytics
dashboard Super Alerts section
```

Telegram alerts are disabled by default through `TELEGRAM_ALERTS_ENABLED=false`.
When re-enabled, Telegram should remain reserved for explicitly selected
high-priority alert types.

Telegram delivery now has retry/backoff and handles Telegram `429 retry_after`.
The Telegram queue is still in-memory and not durable.

## Statistical Events

Purpose:

```text
Detect impulse events, persist them, track future outcomes, and calculate
historical probabilities for pullback/bounce versus continuation.
```

This layer runs in shadow mode beside alerts. It should not replace alerting
until enough completed events exist.

Config:

```text
EVENT_DB_PATH=data/events.db
STAT_EVENT_ENABLED=true
STAT_EVENT_MOVE_THRESHOLD_PCT=6
STAT_EVENT_VOLUME_RATIO_MIN=1.5
STAT_EVENT_COOLDOWN_MINUTES=60
HISTORY_LIMIT_MINUTES=360
```

SQLite tables:

```text
events
event_outcomes
event_stats_cache
```

`events` and `event_outcomes` include data-quality fields captured at event
creation and outcome calculation time:

```text
data_quality_is_usable
data_quality_skip_reasons
data_quality_snapshot
data_quality_history_points
data_quality_history_gap_count
data_quality_last_update_age_ms
data_quality_history_latest_age_ms
outcome_data_quality_*
```

Event creation rule:

```text
(abs(price_change_15m) >= threshold OR abs(price_change_30m) >= threshold)
AND volume_ratio_60m >= STAT_EVENT_VOLUME_RATIO_MIN
AND history timestamps are fresh
AND same symbol/direction cooldown allows
```

Directions:

```text
UP_IMPULSE
DOWN_IMPULSE
```

Outcome windows:

```text
5m
15m
30m
60m
120m
```

Outcome tracking uses `hist:timestamp:{SYMBOL}` and event timestamp to select
post-event prices. This avoids using stale "last N prices" after app downtime.
The dashboard renders concrete event outcomes for 5m, 15m, 30m, and 60m. The
120m outcome remains stored for extended historical analysis and stats.

Stats grouping:

```text
direction
volume_bucket
vwap_bucket
oi_bucket
oi_price_regime
```

Confidence:

```text
<20    LOW
20-49  MEDIUM
50-99  HIGH
100+   STRONG
```

Bias:

```text
LOW_SAMPLE
MEAN_REVERSION
CONTINUATION
NO_EDGE
```

APIs:

```text
GET /api/events/recent?limit=100
GET /api/stats?limit=500
```

## Alt Leaders vs BTC

The Alt Leaders vs BTC page ranks USDT symbols by excess return versus BTC over
the selected window:

```text
GET /alts-vs-btc
GET /relative-strength
GET /api/relative-strength?window=15m&limit=25
```

Supported windows are:

```text
5m, 15m, 1h, 4h, 24h
```

The UI uses timeframe buttons and keeps the rest of the page behavior unchanged.

## BTC Impulse Alt Rotation

This research layer records the strategy idea behind Alt Leaders vs BTC:

```text
BTC rises by BTC_IMPULSE_THRESHOLD_PCT over BTC_IMPULSE_WINDOW
-> store one btc_impulse_events row
-> store btc_impulse_alt_outcomes rows for usable USDT alts
-> store an equal-weight btc_impulse_baskets simulation from excess-return leaders
-> complete 5m / 15m / 30m / 60m outcomes later
```

Default config:

```text
BTC_IMPULSE_ENABLED=true
BTC_IMPULSE_WINDOW=15m
BTC_IMPULSE_THRESHOLD_PCT=1.0
BTC_IMPULSE_COOLDOWN_MINUTES=15
BTC_IMPULSE_MIN_ALT_EXCESS_PCT=3.0
BTC_IMPULSE_BASKET_SIZE=10
BTC_IMPULSE_TAKE_PROFIT_PCT=10.0
BTC_IMPULSE_STOP_LOSS_PCT=-3.0
```

SQLite tables:

```text
btc_impulse_events
btc_impulse_alt_outcomes
btc_impulse_baskets
```

Important stored fields:

```text
btc_impulse_events:
  timestamp_ms, btc_window, window_minutes, btc_change_pct, btc_price,
  market_regime, data_quality_*, status

btc_impulse_alt_outcomes:
  impulse_event_id, symbol, entry_price, entry_alt_change_pct,
  entry_excess_return_pct, volume_ratio, return_5m, return_15m,
  return_30m, return_60m, max_favorable_move, max_adverse_move,
  data_quality_snapshot, status

btc_impulse_baskets:
  impulse_event_id, strategy_name, basket_candidates, basket_weights,
  basket_return_5m, basket_return_15m, basket_return_30m, basket_return_60m,
  basket_max_drawdown, basket_take_profit_hit, basket_stop_hit, status
```

This layer simulates a spot basket; it does not execute orders.

API:

```text
GET /api/btc-impulse-events/recent?limit=50
```

## Dashboard Behavior

Dashboard receives live messages from `web_server.py` through:

```text
WS /ws
```

Sections:

```text
Super Alerts        type=super_alert or Telegram mirror of super_alert
Liquidation Alerts  type=liquidation_alert
Signals             normal scoring alerts only
Statistical Events  persisted impulse events with matching stats when available
```

Visual hierarchy:

- Super Alerts are the highest-priority section and keep the strongest visual
  accent.
- Statistical Events are emphasized as the research/edge layer.
- Liquidation Alerts show 5m liquidation imbalance confirmed by price direction.
- Normal Signals are intentionally quieter and capped to the top 8 cards so
  low-priority scanner noise does not dominate the first screen.
- Signal cards hide deeper context behind `Context` details and keep price,
  tier, status, risk, and trap visible.

Statistical Event cards are intentionally simplified. The main card shows:

```text
symbol
direction
event time
Before event: 15m / 30m move
After event: 5m / 15m / 30m / 60m result from event price
```

Technical metrics are hidden under `Details`: matches, confidence, bias, max
favorable move, pullback or bounce, volume ratio, VWAP distance, OI,
probabilities, and avg returns.

`telegram_alert` mirror events must not update normal `Signals` cards.

If `Updated` shows 1970, Redis contains bad timestamps or an old process is
still running.

## Known Good State

Recent verified expectations:

- `main.py` is the runtime entry point.
- Redis `last_update` uses epoch milliseconds.
- Redis history includes `hist:timestamp:{SYMBOL}`.
- `storage.get_context` attaches `context["quality"]`.
- Data quality uses recent timestamp history for usability and tolerates up to
  `150_000 ms` between recent rollover timestamps.
- Liquidation alerts are dashboard-only and use Redis `liq:events:{SYMBOL}`.
- Super alerts require fresh timestamp history and minimum volume ratio.
- Super alerts skip startup warmup cycles.
- Telegram sends only super alerts and retries failed sends.
- Statistical events persist in `data/events.db`.
- Outcome tracking uses timestamp-aligned Redis history.
- Dashboard separates Super Alerts, Signals, and Statistical Events, with normal
  Signals visually de-emphasized.

## Verification Commands

Tests:

```powershell
python -m unittest test_storage.py test_history_loader.py test_super_alerts.py test_statistical_events.py test_btc_impulse_strategy.py
python -m unittest test_data_quality.py
python -m unittest test_liquidation_alerts.py test_stream.py
python -m py_compile data_quality.py liquidation_alerts.py btc_impulse_strategy.py config.py storage.py history_loader.py data_stream.py super_alerts.py statistical_events.py main.py web_server.py
```

Check app processes:

```powershell
Get-CimInstance Win32_Process -Filter "name = 'python.exe'" |
  Where-Object { $_.CommandLine -match 'main\.py' } |
  Select-Object ProcessId,CommandLine
```

Stop app processes:

```powershell
Get-CimInstance Win32_Process -Filter "name = 'python.exe'" |
  Where-Object { $_.CommandLine -match 'main\.py' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
```

Check port:

```powershell
$port = if ($env:WEB_PORT) { $env:WEB_PORT } else { 8020 }
Get-NetTCPConnection -LocalPort $port -ErrorAction SilentlyContinue
```

Check Redis realtime/history:

```powershell
redis-cli HGETALL realtime:XRPUSDT
redis-cli LLEN hist:price:XRPUSDT
redis-cli LLEN hist:timestamp:XRPUSDT
redis-cli LRANGE hist:timestamp:XRPUSDT -5 -1
```

Check recent super alerts:

```powershell
rg -n "super_alert|Queued Telegram super alert" scanner.log
redis-cli --raw XREVRANGE signal_analytics + - COUNT 1000 | Select-String '"type": "super_alert"'
redis-cli KEYS "super_alert:last:*"
```

Health checks:

```powershell
$port = if ($env:WEB_PORT) { $env:WEB_PORT } else { 8020 }
Invoke-RestMethod -Uri "http://127.0.0.1:$port/health" -TimeoutSec 5
Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/health-report" -TimeoutSec 10
```

Expected healthy data-quality fields:

```text
symbols.configured=100
symbols.unique=100
realtime.fresh_symbols=100
data_quality.usable_symbols=100
data_quality.skip_reasons={}
```

With the current symbol list, `TONUSDT` may be rejected by Bybit. In that case
`fresh_symbols` and `data_quality.usable_symbols` can be `99` until the symbol
list is corrected.

Statistical event APIs:

```powershell
$port = if ($env:WEB_PORT) { $env:WEB_PORT } else { 8020 }
Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/events/recent?limit=10"
Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/stats?limit=20"
```

BTC impulse API:

```powershell
$port = if ($env:WEB_PORT) { $env:WEB_PORT } else { 8020 }
Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/btc-impulse-events/recent?limit=10"
```

## Development Rules

- Keep changes small and verify with tests or Redis after runtime changes.
- Treat `main.py` as the real orchestrator.
- Do not run multiple app instances on the same `WEB_PORT` value.
- Do not reset or overwrite `data/events.db` unless explicitly requested.
- Keep Redis history lists aligned, especially `hist:timestamp`.
- After stream/storage changes, restart app and wait at least one scan cycle.
- Always check `last_update` and `hist:timestamp`; both must be epoch milliseconds.
- If a symbol has no `bid_depth` or `ask_depth`, normal alerts can be filtered out by wash trading logic.
- Current `Squeeze` is a setup alert, not a standalone buy/sell signal.

## Current Technical Debt

High priority:

- Make Telegram queue durable if alert loss is unacceptable.
- Add per-symbol stream health counters.
- Add subscription error counters to metrics.

Medium priority:

- Improve dashboard price formatting by symbol tick size.
- Continue reducing scan loop latency; current health warns when
  `loop_latency_ms >= 10000`.
- Make graceful shutdown await cancelled tasks.
- Close all Redis/aiohttp resources explicitly.
- Avoid blocking `ccxt` calls in `web_server.py`.
- Enrich super alerts with matching statistical edge.
