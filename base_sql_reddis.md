# Application Structure: SQLite + Redis

```text
                            ┌─────────────────────────┐
                            │        Bybit API         │
                            │ WebSocket + REST OHLCV   │
                            └───────────┬─────────────┘
                                        │
             ┌──────────────────────────┴──────────────────────────┐
             │                                                     │
             ▼                                                     ▼
┌─────────────────────────┐                         ┌─────────────────────────┐
│     data_stream.py      │                         │    history_loader.py    │
│ live ticker/trades/book │                         │ loads 360 x 1m OHLCV    │
└───────────┬─────────────┘                         └───────────┬─────────────┘
            │                                                     │
            └──────────────────────┬──────────────────────────────┘
                                   ▼
                         ┌───────────────────┐
                         │    storage.py     │
                         │ Redis read/write  │
                         └─────────┬─────────┘
                                   │
                                   ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                                  Redis                                      │
│                                                                             │
│ realtime:{SYMBOL}                                                           │
│ hist:price:{SYMBOL}                                                         │
│ hist:high:{SYMBOL}                                                          │
│ hist:low:{SYMBOL}                                                           │
│ hist:vol:{SYMBOL}                                                           │
│ hist:open_interest:{SYMBOL}                                                 │
│                                                                             │
│ Streams: signal_analytics, telegram_alerts, signal_confirmations            │
│ Pub/Sub: scanner_alerts, telegram_alerts, statistical_events                 │
│ Health: health:heartbeat:Engine, health:heartbeat:Streamer, system:metrics  │
└───────────────────────────────┬─────────────────────────────────────────────┘
                                │
                                ▼
                         ┌──────────────┐
                         │   main.py    │
                         │ orchestrator │
                         └──────┬───────┘
                                │
      ┌─────────────────────────┼─────────────────────────┐
      │                         │                         │
      ▼                         ▼                         ▼
┌───────────────┐       ┌──────────────────┐      ┌─────────────────────┐
│ analytics.py  │       │ super_alerts.py  │      │ statistical_events.py│
│ old scoring   │       │ 5% move alerts   │      │ statistical edge     │
└───────┬───────┘       └────────┬─────────┘      └──────────┬──────────┘
        │                        │                           │
        ▼                        ▼                           ▼
 normal alerts             super alerts              ┌────────────────┐
        │                        │                   │ event_store.py │
        │                        │                   │ SQLite access  │
        │                        │                   └───────┬────────┘
        │                        │                           ▼
        │                        │                  ┌─────────────────┐
        │                        │                  │ data/events.db  │
        │                        │                  │ events          │
        │                        │                  │ event_outcomes  │
        │                        │                  │ stats_cache     │
        │                        │                  └─────────────────┘
        │                        │
        └─────────────┬──────────┴─────────────┐
                      ▼                        ▼
              Redis Pub/Sub              Redis Streams
              scanner_alerts             signal_analytics
              telegram_alerts            telegram_alerts
              statistical_events         signal_confirmations
                      │
                      ▼
              ┌────────────────┐
              │ web_server.py  │
              │ FastAPI server │
              └───────┬────────┘
                      │
      ┌───────────────┼────────────────┐
      │               │                │
      ▼               ▼                ▼
┌────────────┐ ┌────────────────┐ ┌────────────────┐
│ Dashboard  │ │ REST API       │ │ WebSocket /ws  │
│ index.html │ │ /api/...       │ │ live updates   │
└────────────┘ └────────────────┘ └────────────────┘
```

## Dashboard Flows

```text
Dashboard
├─ Super Alerts
│  └─ telegram_alerts / super_alerts
│
├─ Statistical Events
│  └─ /api/events/recent
│     data/events.db
│
├─ Signals
│  └─ scanner_alerts + /api/recent-alerts
│
└─ Status Bar
   └─ /api/health-report
```

## Statistical Event Flow

```text
Redis history
   ↓
EventDetector
   ↓
events table
   ↓
OutcomeTracker after 5/15/30/60/120m
   ↓
event_outcomes table
   ↓
StatsEngine
   ↓
event_stats_cache table
   ↓
Dashboard Statistical Events
```

## Storage Roles

### Redis

Redis stores fast-changing runtime data:

```text
realtime:{SYMBOL}
hist:price:{SYMBOL}
hist:close:{SYMBOL}
hist:high:{SYMBOL}
hist:low:{SYMBOL}
hist:vol:{SYMBOL}
hist:quote_vol:{SYMBOL}
hist:open_interest:{SYMBOL}
```

It also stores streams, Pub/Sub channels, health keys, and cooldowns:

```text
signal_analytics
telegram_alerts
signal_confirmations
scanner_alerts
statistical_events
health:heartbeat:Engine
health:heartbeat:Streamer
system:metrics
super_alert:last:{SYMBOL}:{direction}
```

### SQLite

SQLite stores durable statistical data:

```text
data/events.db
```

Tables:

```text
events
event_outcomes
event_stats_cache
liquidation_events
liquidation_event_outcomes
liquidation_event_stats_cache
```

SQLite is the source of truth for statistical edge analysis.

## Liquidation AI Statistical Agent

The liquidation AI layer uses both Redis and SQLite.

Runtime flow:

```text
Bybit linear allLiquidation stream
  -> Redis liq:events:{SYMBOL}
  -> main.py liquidation event cycle
  -> optional CoinMarketCap context cache
  -> liquidation_events.py snapshot
  -> SQLite liquidation_events
  -> liquidation_event_outcomes after 5/15/30/60/120m
  -> liquidation_decision.py BUY/SELL/WATCH
  -> /api/liquidation-events/recent
  -> dashboard Liquidation AI
```

Redis keys used by liquidation AI:

```text
liq:events:{SYMBOL}
cmc:context:{SYMBOL}
```

CoinMarketCap context cache:

```text
TTL: CMC_CONTEXT_TTL_SECONDS, default 300 seconds
fields: market_cap, cmc_rank, volume_24h, percent_change_24h, circulating_supply
```

SQLite table roles:

```text
liquidation_events
  full event snapshot at detection time

liquidation_event_outcomes
  price_after, return, favorable move, adverse move, mean reversion
  for 5m, 15m, 30m, 60m, 120m

liquidation_event_stats_cache
  aggregate historical probabilities by event buckets
```

Similarity logic:

```text
strict:
  same symbol + same direction + same liquidation size bucket

broad fallback:
  same direction + liquidation size bucket + market cap bucket + volume bucket + OI bucket
```

Decision mapping:

```text
SHORT_SQUEEZE continuation      -> BUY
LONG_FLUSH continuation         -> SELL
SHORT_SQUEEZE mean reversion    -> SELL
LONG_FLUSH mean reversion       -> BUY
low sample / no edge            -> WATCH
```

Key config:

```text
LIQUIDATION_MIN_TOTAL_USD=10000
LIQUIDATION_DECISION_WINDOW_MINUTES=60
LIQUIDATION_AI_CONTINUATION_THRESHOLD=65
LIQUIDATION_AI_MEAN_REVERSION_THRESHOLD=65
LIQUIDATION_AI_TELEGRAM_ENABLED=false
LIQUIDATION_AI_MIN_CONFIDENCE=HIGH
LIQUIDATION_AI_MIN_SAMPLE_SIZE=50
CMC_CONTEXT_ENABLED=true
CMC_CONTEXT_TTL_SECONDS=300
CMC_API_KEY=
```
