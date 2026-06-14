# Database Structure

This project uses two storage layers:

- Redis for realtime state, rolling market history, streams, Pub/Sub, health, and cooldowns.
- SQLite for durable statistical event storage.

## SQLite

Database file:

```text
data/events.db
```

Owner modules:

```text
event_store.py
statistical_events.py
web_server.py
main.py
```

Purpose:

```text
Store impulse events, track post-event outcomes, and cache aggregated statistical edge groups.
```

### Table: events

Stores one detected statistical impulse event.

Primary key:

```text
id
```

Columns:

| Column | Type | Required | Default | Meaning |
|---|---:|---:|---:|---|
| id | INTEGER | yes | autoincrement | Event id |
| symbol | TEXT | yes |  | Bybit symbol |
| timestamp_ms | REAL | yes |  | Event timestamp, epoch milliseconds |
| direction | TEXT | yes |  | `UP_IMPULSE` or `DOWN_IMPULSE` |
| current_price | REAL | yes |  | Price at event creation |
| price_change_5m | REAL | no |  | 5 minute price change, percent |
| price_change_15m | REAL | no |  | 15 minute price change, percent |
| price_change_30m | REAL | no |  | 30 minute price change, percent |
| volume_ratio_60m | REAL | no |  | Recent volume versus 60 minute baseline |
| vwap_60m | REAL | no |  | 60 minute VWAP |
| vwap_120m | REAL | no |  | 120 minute VWAP |
| vwap_distance_60m_pct | REAL | no |  | Price distance from 60 minute VWAP, percent |
| vwap_distance_120m_pct | REAL | no |  | Price distance from 120 minute VWAP, percent |
| atr_15m_pct | REAL | no |  | ATR over 15 minutes, percent of price |
| impulse_atr_15m | REAL | no |  | Impulse size normalized by ATR |
| open_interest | REAL | no |  | Current open interest, if available |
| open_interest_change_5m | REAL | no |  | OI change over 5 minutes, percent |
| open_interest_change_15m | REAL | no |  | OI change over 15 minutes, percent |
| open_interest_change_30m | REAL | no |  | OI change over 30 minutes, percent |
| volume_bucket | TEXT | no |  | Volume bucket, for stats grouping |
| vwap_bucket | TEXT | no |  | VWAP distance bucket, for stats grouping |
| oi_bucket | TEXT | no |  | OI change bucket, for stats grouping |
| oi_price_regime | TEXT | no |  | Price/OI regime |
| status | TEXT | yes | `PENDING` | `PENDING`, `COMPLETED`, `EXPIRED`, `INVALID` |
| created_at_ms | REAL | yes |  | Insert timestamp, epoch milliseconds |
| updated_at_ms | REAL | yes |  | Last update timestamp, epoch milliseconds |

Indexes:

```text
idx_events_symbol_time      (symbol, timestamp_ms)
idx_events_status_time      (status, timestamp_ms)
idx_events_group            (direction, volume_bucket, vwap_bucket, oi_bucket, oi_price_regime)
```

Creation rule:

```text
abs(price_change_15m) >= 6%
OR abs(price_change_30m) >= 6%
AND volume_ratio_60m >= 1.5
```

Duplicate protection:

```text
same symbol + same direction cannot create another event for 60 minutes
```

### Table: event_outcomes

Stores future performance for each event.

Primary key:

```text
event_id
```

Foreign key:

```text
event_outcomes.event_id -> events.id
```

Columns:

| Column | Type | Required | Meaning |
|---|---:|---:|---|
| event_id | INTEGER | yes | Linked event id |
| symbol | TEXT | yes | Bybit symbol |
| event_timestamp_ms | REAL | yes | Original event timestamp |
| future_return_5m | REAL | no | Close return after 5 minutes, percent |
| future_return_15m | REAL | no | Close return after 15 minutes, percent |
| future_return_30m | REAL | no | Close return after 30 minutes, percent |
| future_return_60m | REAL | no | Close return after 60 minutes, percent |
| future_return_120m | REAL | no | Close return after 120 minutes, percent |
| max_favorable_5m | REAL | no | Best move with impulse over 5 minutes |
| max_favorable_15m | REAL | no | Best move with impulse over 15 minutes |
| max_favorable_30m | REAL | no | Best move with impulse over 30 minutes |
| max_favorable_60m | REAL | no | Best move with impulse over 60 minutes |
| max_favorable_120m | REAL | no | Best move with impulse over 120 minutes |
| max_adverse_5m | REAL | no | Worst move against impulse over 5 minutes |
| max_adverse_15m | REAL | no | Worst move against impulse over 15 minutes |
| max_adverse_30m | REAL | no | Worst move against impulse over 30 minutes |
| max_adverse_60m | REAL | no | Worst move against impulse over 60 minutes |
| max_adverse_120m | REAL | no | Worst move against impulse over 120 minutes |
| pullback_or_bounce_5m | REAL | no | Pullback/bounce magnitude over 5 minutes |
| pullback_or_bounce_15m | REAL | no | Pullback/bounce magnitude over 15 minutes |
| pullback_or_bounce_30m | REAL | no | Pullback/bounce magnitude over 30 minutes |
| pullback_or_bounce_60m | REAL | no | Pullback/bounce magnitude over 60 minutes |
| pullback_or_bounce_120m | REAL | no | Pullback/bounce magnitude over 120 minutes |
| completed_at_ms | REAL | no | Timestamp when all outcome windows are complete |

Window rules:

```text
UP_IMPULSE:
  max_favorable = upward continuation
  max_adverse = downward move against impulse
  pullback_or_bounce = absolute adverse move

DOWN_IMPULSE:
  max_favorable = downward continuation
  max_adverse = upward bounce against impulse
  pullback_or_bounce = adverse bounce
```

### Table: event_stats_cache

Stores aggregated statistical edge groups.

Primary key:

```text
id
```

Unique key:

```text
direction, volume_bucket, vwap_bucket, oi_bucket, oi_price_regime
```

Columns:

| Column | Type | Required | Meaning |
|---|---:|---:|---|
| id | INTEGER | yes | Stats group id |
| direction | TEXT | yes | `UP_IMPULSE` or `DOWN_IMPULSE` |
| volume_bucket | TEXT | yes | Volume ratio bucket |
| vwap_bucket | TEXT | yes | VWAP distance bucket |
| oi_bucket | TEXT | yes | Open interest bucket |
| oi_price_regime | TEXT | yes | Price/OI regime |
| sample_size | INTEGER | yes | Completed event count in group |
| prob_pullback_or_bounce_1pct | REAL | yes | Probability of pullback/bounce >= 1% |
| prob_pullback_or_bounce_2pct | REAL | yes | Probability of pullback/bounce >= 2% |
| prob_pullback_or_bounce_3pct | REAL | yes | Probability of pullback/bounce >= 3% |
| prob_pullback_or_bounce_5pct | REAL | yes | Probability of pullback/bounce >= 5% |
| prob_continuation_1pct | REAL | yes | Probability of continuation >= 1% |
| prob_continuation_2pct | REAL | yes | Probability of continuation >= 2% |
| prob_continuation_3pct | REAL | yes | Probability of continuation >= 3% |
| prob_continuation_5pct | REAL | yes | Probability of continuation >= 5% |
| avg_return_30m | REAL | yes | Average future return after 30 minutes |
| avg_return_60m | REAL | yes | Average future return after 60 minutes |
| avg_return_120m | REAL | yes | Average future return after 120 minutes |
| median_return_30m | REAL | yes | Median future return after 30 minutes |
| median_return_60m | REAL | yes | Median future return after 60 minutes |
| median_return_120m | REAL | yes | Median future return after 120 minutes |
| avg_max_adverse_60m | REAL | yes | Average adverse move over 60 minutes |
| avg_max_favorable_60m | REAL | yes | Average favorable move over 60 minutes |
| bias | TEXT | yes | `LOW_SAMPLE`, `MEAN_REVERSION`, `CONTINUATION`, `NO_EDGE` |
| confidence | TEXT | yes | `LOW`, `MEDIUM`, `HIGH`, `STRONG` |
| updated_at_ms | REAL | yes | Last stats rebuild timestamp |

Confidence rules:

```text
sample_size < 20    -> LOW
20..49              -> MEDIUM
50..99              -> HIGH
100+                -> STRONG
```

### Table: liquidation_events

Stores one durable liquidation statistical event snapshot.

Primary key:

```text
id
```

Important columns:

| Column | Type | Meaning |
|---|---:|---|
| symbol | TEXT | Bybit symbol |
| timestamp_ms | REAL | Event timestamp, epoch milliseconds |
| direction | TEXT | `SHORT_SQUEEZE` or `LONG_FLUSH` |
| event_price | REAL | Price at event creation |
| price_change_5m | REAL | 5 minute price change, percent |
| price_change_15m | REAL | 15 minute price change, percent |
| volume_ratio_60m | REAL | Recent volume versus 60 minute baseline |
| long_liq_usd_5m | REAL | Long liquidations over the configured window |
| short_liq_usd_5m | REAL | Short liquidations over the configured window |
| total_liq_usd_5m | REAL | Total liquidation notional |
| liq_imbalance_ratio | REAL | Dominant side versus opposite side |
| bid_depth | REAL | Bid-side depth from Redis realtime state |
| ask_depth | REAL | Ask-side depth from Redis realtime state |
| depth_imbalance | REAL | Bid depth versus ask depth |
| volume_depth_ratio | REAL | Minute volume divided by available depth |
| open_interest | REAL | Current OI if available |
| open_interest_change_15m | REAL | OI change over 15 minutes if available |
| market_cap | REAL | CoinMarketCap market cap |
| cmc_rank | INTEGER | CoinMarketCap rank |
| volume_24h | REAL | CoinMarketCap 24h volume |
| percent_change_24h | REAL | CoinMarketCap 24h price change |
| circulating_supply | REAL | CoinMarketCap circulating supply |
| market_cap_bucket | TEXT | Market cap group for broad similarity search |
| liq_size_bucket | TEXT | `0-100k`, `100k-500k`, `500k-1m`, `1m-5m`, `5m+` |
| liq_imbalance_bucket | TEXT | Liquidation imbalance group |
| price_move_bucket | TEXT | Price move group |
| volume_bucket | TEXT | Volume ratio group |
| oi_bucket | TEXT | OI regime group |
| status | TEXT | `PENDING`, `COMPLETED`, `EXPIRED`, `INVALID` |

### Table: liquidation_event_outcomes

Stores post-event outcomes for each liquidation event.

Primary key:

```text
event_id
```

Outcome windows:

```text
5m, 15m, 30m, 60m, 120m
```

Column families:

```text
price_after_{window}m
future_return_{window}m
max_favorable_{window}m
max_adverse_{window}m
mean_reversion_{window}m
```

Direction rules:

```text
SHORT_SQUEEZE:
  max_favorable = upward continuation
  max_adverse = downward reversal
  mean_reversion = downward reversal magnitude

LONG_FLUSH:
  max_favorable = downward continuation
  max_adverse = upward reversal
  mean_reversion = upward reversal magnitude
```

### Table: liquidation_event_stats_cache

Stores cached aggregate groups for completed liquidation events. Dynamic
similarity stats for the AI decision can also be calculated directly from
`liquidation_events` and `liquidation_event_outcomes`.

Unique key:

```text
direction, liq_size_bucket, liq_imbalance_bucket, price_move_bucket, volume_bucket, oi_bucket
```

Important columns:

| Column | Type | Meaning |
|---|---:|---|
| market_cap_bucket | TEXT | Broad peer group context |
| stats_mode | TEXT | `strict` or `broad` |
| sample_size | INTEGER | Completed event count |
| continuation_count | INTEGER | Events with favorable move >= 1% |
| mean_reversion_count | INTEGER | Events with reversal move >= 1% |
| continuation_probability | REAL | Continuation probability, percent |
| mean_reversion_probability | REAL | Mean reversion probability, percent |
| avg_return_15m | REAL | Average 15m return |
| avg_return_60m | REAL | Average 60m return |
| median_return_15m | REAL | Median 15m return |
| median_return_60m | REAL | Median 60m return |
| bias | TEXT | `LOW_SAMPLE`, `MEAN_REVERSION`, `CONTINUATION`, `NO_EDGE` |
| confidence | TEXT | `LOW`, `MEDIUM`, `HIGH`, `STRONG` |

## Redis

Redis is configured through:

```text
REDIS_HOST
REDIS_PORT
REDIS_DB
REDIS_PASSWORD
```

Owner modules:

```text
storage.py
history_loader.py
main.py
web_server.py
monitor.py
super_alerts.py
```

Redis contains volatile live data and rolling history. It is not the durable
source of truth for statistical events.

### Realtime Hash

Key:

```text
realtime:{SYMBOL}
```

Fields:

| Field | Type | Writer | Meaning |
|---|---:|---|---|
| last_price | float | `update_ticker` | Last ticker price |
| last_update | epoch ms | `update_ticker` | Last ticker update timestamp |
| minute_vol | float | `update_trades`, reset by `rollover_minute` | Current minute trade volume |
| total_cvd | float | `update_trades` | Cumulative buy/sell volume delta |
| bid_depth | float | `update_orderbook` | Bid depth within 0.5% |
| ask_depth | float | `update_orderbook` | Ask depth within 0.5% |
| liquidations | float | `update_liquidations` | Rolling liquidation amount |
| open_interest | float | `update_open_interest` | Current OI if a feed provides it |
| open_interest_update | epoch ms | `update_open_interest` | OI update timestamp |

### Rolling History Lists

Max length:

```text
HISTORY_LIMIT_MINUTES = 360
```

Keys:

```text
hist:price:{SYMBOL}
hist:close:{SYMBOL}
hist:high:{SYMBOL}
hist:low:{SYMBOL}
hist:vol:{SYMBOL}
hist:quote_vol:{SYMBOL}
hist:open_interest:{SYMBOL}
```

Meaning:

| Key | Type | Meaning |
|---|---:|---|
| hist:price:{SYMBOL} | list[float] | Rolling close price history |
| hist:close:{SYMBOL} | list[float] | Rolling close price history |
| hist:high:{SYMBOL} | list[float] | Rolling high history |
| hist:low:{SYMBOL} | list[float] | Rolling low history |
| hist:vol:{SYMBOL} | list[float] | Rolling base volume history |
| hist:quote_vol:{SYMBOL} | list[float] | Rolling quote volume estimate |
| hist:open_interest:{SYMBOL} | list[float] | Rolling open interest history |

Ordering:

```text
oldest -> newest
```

History is filled by:

```text
HistoryLoader.fetch_and_store_history()
RedisStorage.rollover_minute()
```

Current limitation:

```text
HistoryLoader fills high/low/close from Bybit OHLCV.
Live rollover derives high/low/close from current last_price.
Open interest is schema-ready but not yet populated by a real Bybit OI feed.
```

### Redis Streams

#### signal_analytics

Durable stream for normal scanner alert snapshots.

Entry field:

```text
data = JSON alert payload
```

Payload shape:

```json
{
  "symbol": "BTCUSDT",
  "score": 25.4,
  "price": 73000.0,
  "timestamp": 1780295561307,
  "reasoning": ["Score Components"],
  "intelligence": {}
}
```

#### telegram_alerts

Durable mirror of Telegram-level super alerts.

Entry field:

```text
data = JSON alert payload
```

Used by:

```text
/api/recent-telegram-alerts
Super Alerts dashboard section
```

#### signal_confirmations

Durable stream for delayed follow-up of normal scanner alerts.

Entry field:

```text
data = JSON confirmation payload
```

Payload fields:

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

### Redis Pub/Sub Channels

Pub/Sub is not durable. If no dashboard is connected, messages are lost.

Channels:

```text
scanner_alerts
telegram_alerts
statistical_events
```

Usage:

| Channel | Publisher | Subscriber | Meaning |
|---|---|---|---|
| scanner_alerts | `main.py` | `web_server.py` | Normal alerts and super alerts |
| telegram_alerts | `main.py` | `web_server.py` | Telegram-grade super alert mirror |
| statistical_events | `main.py` | `web_server.py` | New statistical impulse events |

### Health And Metrics

Keys:

```text
health:heartbeat:Engine
health:heartbeat:Streamer
system:metrics
```

Typical metrics:

```text
msgs_per_sec
loop_latency_ms
stat_events_created
stat_events_completed
stat_groups
```

Used by:

```text
/api/health-report
dashboard status bar
```

### Super Alert Cooldowns

Keys:

```text
super_alert:last:{SYMBOL}:{direction}
```

Purpose:

```text
Prevent duplicate super alerts for same symbol and direction within cooldown window.
```

Default cooldown:

```text
SUPER_ALERT_COOLDOWN_MINUTES = 30
```

## API Endpoints Backed By Storage

SQLite-backed:

```text
GET /api/events/recent?limit=100
GET /api/stats?limit=500
```

Redis-backed:

```text
GET /api/recent-alerts?limit=100
GET /api/recent-telegram-alerts?limit=50
GET /api/health-report
GET /health
```

## Verification Commands

SQLite schema:

```powershell
python -c "import sqlite3; c=sqlite3.connect('data/events.db'); print(c.execute('SELECT name FROM sqlite_master WHERE type=''table''').fetchall())"
```

Recent statistical events:

```powershell
Invoke-RestMethod "http://127.0.0.1:8000/api/events/recent?limit=10"
```

Statistical groups:

```powershell
Invoke-RestMethod "http://127.0.0.1:8000/api/stats?limit=10"
```

Redis history length:

```powershell
redis-cli LLEN hist:price:BTCUSDT
redis-cli LLEN hist:vol:BTCUSDT
redis-cli LLEN hist:high:BTCUSDT
redis-cli LLEN hist:low:BTCUSDT
```

Redis realtime:

```powershell
redis-cli HGETALL realtime:BTCUSDT
```

Health:

```powershell
Invoke-RestMethod "http://127.0.0.1:8000/api/health-report"
```
