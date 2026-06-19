# Architecture

## System Role

The project is a real-time Bybit spot scanner. It is organized around one
runtime orchestrator, Redis as the live state store, SQLite as the statistical
event database, and FastAPI as the dashboard/API layer.

The current production runner is:

```powershell
python -u main.py
```

FastAPI listens on `WEB_PORT`; the default from `config.py` is `8020`.

## Component Map

```text
                    +-----------------------+
                    |       Bybit Spot      |
                    |  WebSocket / OHLCV    |
                    +----------+------------+
                               |
                 +-------------+-------------+
                 |                           |
          history_loader.py            data_stream.py
          startup OHLCV                live stream
                 |                           |
                 +-------------+-------------+
                               |
                           storage.py
                        Redis live state
                        data quality
                               |
              +----------------+----------------+
              |                |                |
          main.py          web_server.py   monitor.py
       scan/event loop      dashboard/API   health
              |
  +-----------+------------+----------------+
  |                        |                |
analytics.py          super_alerts.py  statistical_events.py
normal scoring        large moves      persisted edge layer
liquidation_alerts.py liquidation pressure
liquidation_events.py liquidation statistical snapshots
liquidation_decision.py probability decision
market_context.py     CoinMarketCap context cache
relative_strength.py  Alt Leaders vs BTC rankings
btc_impulse_strategy.py BTC impulse alt-rotation research
  |                        |                |
  +-----------+------------+                |
              |                             |
       Redis Pub/Sub/Streams                |
              |                             |
        web_server.py                  event_store.py
              |                         SQLite DB
              |                             |
       browser dashboard              data/events.db
```

## Runtime Lifecycle

`CryptoScanner.run()` in `main.py` performs the startup sequence:

1. Load recent OHLCV history through `HistoryLoader`.
2. Start `BybitDataStream`.
3. Start `telegram_worker`.
4. Start `confirmation_worker`.
5. Start FastAPI/uvicorn in a background thread.
6. Enter `main_loop()`.

`main_loop()` runs once per minute:

1. Read Redis context for all configured symbols.
2. Generate normal scoring alerts.
3. Generate super alerts after warmup.
4. Publish alerts to Redis Pub/Sub and Streams.
5. Queue Telegram only for super alerts.
6. Rollover current minute into Redis history.
7. Process statistical event detection and outcomes.
8. Process BTC impulse alt-rotation detection and basket/outcome tracking.
9. Process liquidation statistical events, event outcomes, AI decisions,
   decision outcomes, and decision performance stats.
10. Update health metrics.

## Redis Storage Contract

Redis is the source of truth for current live market state and rolling history.

### Realtime Hash

```text
realtime:{SYMBOL}
```

Fields:

```text
last_price
last_update
minute_vol
total_cvd
bid_depth
ask_depth
open_interest
open_interest_update
```

`last_update` must be Unix epoch milliseconds.

### Rolling History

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

Storage rules:

- All lists for a symbol must stay aligned by index.
- Newest values are stored at the list tail.
- `RedisStorage.rollover_minute()` appends live values and trims lists.
- `HistoryLoader` initializes lists from Bybit OHLCV.
- `hist:timestamp:{SYMBOL}` is required by super alerts and statistical outcomes.

### Data Quality Snapshot

Every `RedisStorage.get_context(symbol)` result includes:

```text
context["quality"]
```

`data_quality.py` checks realtime freshness, timestamp freshness, monotonic
history, minute gaps, core history length alignment, price availability, enough
history, and depth availability.

The usability gate checks the recent working tail of timestamp history, not the
entire retained Redis history. This prevents old downtime gaps from blocking
signals after the stream has recovered. The current recent timestamp gap
tolerance is `150_000 ms` to account for scan-loop latency across 100 symbols.

Consumers use this report before calculating signals:

- normal scoring skips unusable data and requires depth;
- super alerts skip unusable data before checking the price-move window;
- statistical event detection skips unusable data before creating events;
- statistical event SQLite rows store data-quality snapshots for event and
  outcome rows;
- `/api/health-report` summarizes usable symbols and skip reasons.

## Alert Architecture

### Liquidation Alert

Liquidation alerts are created by `liquidation_alerts.py` from Bybit linear
public WebSocket `allLiquidation.{SYMBOL}` events.

Storage:

```text
liq:events:{SYMBOL}
```

`S=Buy` is treated as a long liquidation and `S=Sell` as a short liquidation.

Trigger:

```text
total liquidation notional >= LIQUIDATION_MIN_TOTAL_USD
AND imbalance ratio >= LIQUIDATION_IMBALANCE_RATIO
AND abs(price_change_5m_pct) >= LIQUIDATION_MIN_PRICE_CHANGE_PCT
AND price direction confirms the liquidation side
AND cooldown key does not exist
```

Destination:

```text
scanner_alerts Pub/Sub
signal_analytics Stream
dashboard Liquidation Alerts section
```

Liquidation alerts do not go to Telegram.

### Liquidation AI Statistical Agent

This layer is separate from the dashboard-only liquidation alert. It creates a
durable event when liquidation pressure is large enough and price confirms the
side, then stores the full market snapshot for later outcome analysis.

Inputs:

```text
Bybit linear liquidation stream
Redis spot market context
Redis liquidation context
CoinMarketCap quotes context, cached for 300 seconds
SQLite historical liquidation outcomes
SQLite historical decision outcomes
```

Snapshot owner:

```text
liquidation_events.py
```

Decision owner:

```text
liquidation_decision.py
```

SQLite owner:

```text
event_store.py
```

Stored context includes liquidation USD, direction, price move, volume ratio,
orderbook depth, open interest fields when available, exhaustion context,
relative strength versus BTC, and CoinMarketCap fields:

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

Outcome windows:

```text
5m, 15m, 30m, 60m, 120m
```

Similarity search:

```text
strict: same symbol + direction + liquidation/imbalance/price/volume/OI buckets
broad:  same direction + liquidation/imbalance/price/volume/OI buckets + market cap bucket
```

Decision mapping:

```text
SHORT_SQUEEZE continuation   -> LONG
LONG_FLUSH continuation      -> SHORT
SHORT_SQUEEZE mean reversion -> SHORT
LONG_FLUSH mean reversion    -> LONG
low sample / no edge         -> WATCH
```

Decision persistence:

```text
liquidation_decisions
liquidation_decision_outcomes
liquidation_decision_stats
```

Decision outcomes are calculated for `LONG` and `SHORT` decisions on:

```text
5m, 15m, 30m, 60m, 120m
```

Performance stats are grouped by signal, mode, confidence, stats mode,
exhaustion state, relative strength state, and edge-score bucket.

Dashboard/API:

```text
/api/liquidation-events/recent
/api/liquidation-decisions/recent
/api/liquidation-decision/{decision_id}/outcomes
/api/liquidation-decision-stats
```

Telegram:

```text
LIQUIDATION_AI_TELEGRAM_ENABLED=false by default
```

### Normal Scoring Alert

Normal alerts are created by `main.py::scan_symbol`.

Inputs:

```text
prices
volumes
realtime minute_vol
bid_depth / ask_depth
BTC price history
```

Calculations:

```text
volume z-score
Bollinger squeeze
relative strength versus BTC
weighted total score
```

Absorption is not part of active normal scoring right now. It should only be
restored after real CVD history is stored and validated.

Destination:

```text
scanner_alerts Pub/Sub
signal_analytics Stream
dashboard Signals section
confirmation_queue
```

Normal scoring alerts do not go to Telegram.

### Super Alert

Super alerts are created by `super_alerts.py`.

Trigger:

```text
price moves by SUPER_ALERT_CHANGE_PCT from recent high/low
AND volume_ratio_60m >= SUPER_ALERT_VOLUME_RATIO_MIN
AND timestamp history is fresh and not gapped
AND cooldown key does not exist
```

Startup protection:

```text
SUPER_ALERT_WARMUP_CYCLES=2
```

Cooldown:

```text
super_alert:last:{SYMBOL}:{direction}
```

Destination:

```text
scanner_alerts Pub/Sub
signal_analytics Stream
dashboard Super Alerts section
Telegram queue
```

Telegram sends only super alerts.

## Statistical Event Architecture

The statistical event layer is a shadow-mode edge collection system. It is not
the main alerting system.

Files:

```text
statistical_events.py
event_store.py
data/events.db
```

### Detector

`EventDetector` creates impulse events when:

```text
(abs(price_change_15m) >= threshold OR abs(price_change_30m) >= threshold)
AND volume_ratio_60m >= minimum
AND Redis timestamp history is fresh
AND no same-symbol/same-direction event exists inside cooldown
```

Directions:

```text
UP_IMPULSE
DOWN_IMPULSE
```

### Outcome Tracker

`OutcomeTracker` calculates future outcome windows:

```text
5m
15m
30m
60m
120m
```

It selects prices by comparing `hist:timestamp:{SYMBOL}` with the event
timestamp. This avoids treating stale Redis history as live post-event data.
The dashboard renders 5m, 15m, 30m, and 60m outcomes. The 120m window is kept in
SQLite and stats for extended analysis.
The default card view shows only before-event move and after-event result.
Historical edge and technical outcome metrics are behind the card `Details`
section.

### Stats Engine

`StatsEngine` groups completed events by:

```text
direction
volume_bucket
vwap_bucket
oi_bucket
oi_price_regime
```

It rebuilds cached probabilities and bias labels in `event_stats_cache`.

## SQLite Contract

Database:

```text
data/events.db
```

Tables:

```text
events
event_outcomes
event_stats_cache
btc_impulse_events
btc_impulse_alt_outcomes
btc_impulse_baskets
```

`events` stores the event-time data-quality snapshot and `event_outcomes` stores
the outcome-time data-quality snapshot. The fields include usability, skip
reasons, serialized quality JSON, history point count, gap count, and freshness
ages.

The `btc_impulse_*` tables store the Alt Leaders vs BTC strategy research layer:
one BTC impulse row, per-alt entry/outcome rows, and an equal-weight basket
simulation. This is analysis state only; no orders are executed.

This database is runtime state. Do not delete or reset it unless the task
explicitly asks for a reset or migration.

## Web Server Architecture

`web_server.py` main routes:

```text
GET /                     dashboard
GET /relative-strength    Alt Leaders vs BTC page
GET /alts-vs-btc          Alt Leaders vs BTC alias
WS  /ws                   realtime dashboard updates
GET /health               compact health
GET /health-report        HTML health report
GET /api/health-report    detailed health report
GET /api/relative-strength
GET /api/recent-alerts
GET /api/recent-telegram-alerts
GET /api/events/recent
GET /api/stats
GET /api/btc-impulse-events/recent
GET /api/liquidation-events/recent
GET /api/liquidation-decisions/recent
GET /api/liquidation-decision/{decision_id}/outcomes
GET /api/liquidation-decision-stats
GET /api/liquidation-bursts/recent
GET /api/liquidation-burst/{burst_id}
GET /api/liquidation-burst-stats
GET /api/liquidation-stats
```

On startup it subscribes to:

```text
scanner_alerts
telegram_alerts
statistical_events
```

Then it fans messages out to connected WebSocket clients.

## Dashboard Sections

```text
Super Alerts
Liquidation Alerts
Signals
Statistical Events
```

Routing rules:

- `type=super_alert` renders in Super Alerts.
- `type=telegram_alert` with `source_type=super_alert` mirrors Super Alerts.
- `type=liquidation_alert` renders in Liquidation Alerts.
- normal scoring alerts render in Signals.
- statistical events render in Statistical Events.

Visual priority rules:

- Super Alerts keep the strongest accent because they are Telegram-grade.
- Liquidation Alerts show 5m liquidation imbalance confirmed by price direction.
- Statistical Events remain prominent as the persisted edge layer.
- Normal Signals are visually quieter and capped to the top 8 cards.

## Configuration Surface

Key runtime settings live in `config.py` and are loaded from `.env` where
applicable.

```text
SYMBOLS
REDIS_HOST
REDIS_PORT
REDIS_DB
REDIS_PASSWORD
TELEGRAM_BOT_TOKEN
TELEGRAM_CHAT_ID
WASH_TRADING_RATIO
SCORING_WEIGHTS
HISTORY_LIMIT_MINUTES
SUPER_ALERT_*
STAT_EVENT_*
BTC_IMPULSE_*
TELEGRAM_SEND_*
EVENT_DB_PATH
LIQUIDATION_*
```

## Invariants

These rules must hold after changes:

- `main.py` remains the production orchestrator.
- Redis timestamps are epoch milliseconds.
- Rolling history lists stay aligned by index.
- `hist:timestamp:{SYMBOL}` exists wherever price history exists.
- `context["quality"]` exists on Redis context reads.
- Data-quality usability is based on recent fresh history, not old retained
  downtime gaps.
- Super alerts do not fire on stale/gapped timestamp history.
- Telegram sends only super alerts.
- Telegram alert enqueueing is disabled by default unless
  `TELEGRAM_ALERTS_ENABLED=true`.
- Liquidation alerts remain dashboard-only.
- Statistical events persist to SQLite.
- BTC impulse alt-rotation events persist to SQLite and remain simulation-only.
- Outcome tracking uses timestamp-aligned post-event data.
- Dashboard sections stay separated by alert type.

## Extension Guidelines

When adding a new signal:

1. Decide if it is a normal scoring signal, a super alert, or a statistical event.
2. Define the Redis context it needs.
3. Add config thresholds in `config.py`.
4. Add payload fields that the dashboard can render without guessing.
5. Add tests for trigger and non-trigger cases.
6. Verify with Redis and dashboard after one full scan cycle.

When changing storage:

1. Update `storage.py`.
2. Update `history_loader.py` if startup history needs the same field.
3. Update `RedisStorage.get_context`.
4. Update tests.
5. Check list lengths and timestamp alignment in Redis.

When changing statistical events:

1. Update `statistical_events.py`.
2. Update `event_store.py` only if schema changes are required.
3. Add migration logic if changing SQLite tables.
4. Keep old `data/events.db` safe unless explicitly resetting.
5. Run `test_statistical_events.py`.

## Verification Checklist

```powershell
python -m unittest test_storage.py test_history_loader.py test_super_alerts.py test_statistical_events.py
python -m unittest test_data_quality.py
python -m unittest test_liquidation_alerts.py test_stream.py
python -m py_compile data_quality.py liquidation_alerts.py config.py storage.py history_loader.py data_stream.py super_alerts.py statistical_events.py main.py web_server.py
```

Runtime checks:

```powershell
redis-cli HGETALL realtime:XRPUSDT
redis-cli LLEN hist:price:XRPUSDT
redis-cli LLEN hist:timestamp:XRPUSDT
redis-cli LRANGE hist:timestamp:XRPUSDT -5 -1
$port = if ($env:WEB_PORT) { $env:WEB_PORT } else { 8020 }
Invoke-RestMethod -Uri "http://127.0.0.1:$port/health" -TimeoutSec 5
Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/events/recent?limit=10"
Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/stats?limit=20"
```
