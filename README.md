# EdgePulse

AI strategy agent for crypto markets.

BNB Hack submission target:

```text
Track 2: Strategy Skills
```

EdgePulse monitors 100 crypto pairs in real time, detects price impulses, volume
confirmation, liquidation pressure, and historical outcomes, then returns
transparent strategy decisions:

```text
LONG
SHORT
WATCH
```

The current implementation is a decision-support and strategy layer. It does
not execute trades on-chain yet. The Track 1 roadmap is to connect approved
decisions to Trust Wallet Agent Kit for local signing and BNB Chain execution
with strict risk limits.

## BNB Hack Positioning

EdgePulse is designed as a CoinMarketCap-powered Strategy Skill:

```text
market data in -> explainable strategy decision out
```

The agent does not blindly trade on one indicator. It combines:

- price impulse;
- volume confirmation;
- liquidation pressure;
- historical event outcomes;
- confidence and sample-size checks.

If the evidence is weak, the strategy returns:

```text
WATCH
```

This is intentional risk management. Refusing to trade when the historical
sample is too small is part of the strategy.

## Demo

Start demo mode:

```bash
DEMO_MODE=true .venv/bin/python scripts/seed_demo_data.py --reset
DEMO_MODE=true .venv/bin/python -u main.py
```

Open:

```text
http://localhost:8020
```

Check readiness:

```bash
.venv/bin/python scripts/demo_check.py
```

Expected result:

```text
READY: demo dashboard is ready for presentation.
```

Demo documents:

```text
DEMO.md            runbook for the presentation demo
PITCH.md           hackathon pitch and video script
STRATEGY_SPEC.md   Track 2 strategy specification
ARCHITECTURE.md    runtime architecture
```

## Original Runtime Scope

EdgePulse is built on a real-time Bybit spot market scanner with Redis-backed
live state, rolling market history, minute-based signal scoring, independent
super alerts, a statistical event edge layer, Telegram delivery for
high-priority moves, and a FastAPI web dashboard.

## Current Runtime

Production entry point:

```powershell
python -u main.py
```

Dashboard:

```text
http://localhost:8020
```

Do not use `app.py` or `scanner.py` as the production runner. Those files are
older synchronous paths and do not represent the current alert pipeline.

## What Starts With `main.py`

- historical OHLCV loader;
- Bybit spot WebSocket streamer;
- FastAPI dashboard server;
- scanner loop, once per minute;
- super alert detector;
- statistical event detector and outcome tracker;
- BTC impulse alt-rotation detector and outcome tracker;
- liquidation alert detector;
- liquidation statistical event, decision, outcome, and stats trackers;
- Telegram queue worker;
- signal confirmation worker.

## Core Files

```text
main.py                 runtime orchestrator and scan loop
data_stream.py          Bybit spot WebSocket ingestion
storage.py              Redis realtime/history storage
history_loader.py       startup OHLCV history loader
analytics.py            scoring indicators
data_quality.py         shared realtime/history quality checks
liquidation_alerts.py   5m liquidation pressure detector
liquidation_events.py   liquidation statistical event snapshots/outcomes
liquidation_decision.py probability-based liquidation signal decision
market_context.py       CoinMarketCap context cache for liquidation events
relative_strength.py    Alt Leaders vs BTC ranking
btc_impulse_strategy.py BTC impulse alt-rotation research
super_alerts.py         independent large move alert layer
statistical_events.py   event detector, outcome tracker, stats engine
event_store.py          SQLite persistence for statistical events and research layers
web_server.py           FastAPI dashboard, API, WebSocket fanout
templates/index.html    dashboard UI
config.py               symbols, thresholds, credentials, logging
```

## Data Flow

```text
Bybit spot WebSocket
  -> data_stream.py
  -> storage.py
  -> Redis realtime and history
  -> main.py scan loop
  -> Redis Pub/Sub and Streams
  -> web_server.py
  -> browser dashboard

main.py super alerts
  -> asyncio Telegram queue
  -> Telegram Bot API

main.py statistical events
  -> event_store.py
  -> data/events.db
  -> web_server.py APIs
  -> dashboard Statistical Events section

main.py liquidation alerts
  -> Bybit linear allLiquidation stream
  -> Redis liq:events:{SYMBOL}
  -> dashboard Liquidation Alerts section

main.py liquidation statistical AI
  -> liquidation_events.py full event snapshot
  -> market_context.py CoinMarketCap cached context
  -> event_store.py liquidation_events/liquidation_outcomes/liquidation_stats
  -> liquidation_decision.py LONG/SHORT/WATCH probability decision
  -> web_server.py /api/liquidation-events/recent
  -> dashboard Liquidation AI section

web dashboard Alt Leaders vs BTC
  -> relative_strength.py
  -> /api/relative-strength
  -> /relative-strength and /alts-vs-btc

main.py BTC impulse alt rotation
  -> btc_impulse_strategy.py
  -> event_store.py btc_impulse_events / btc_impulse_alt_outcomes / btc_impulse_baskets
  -> web_server.py /api/btc-impulse-events/recent
```

## Redis Keys

Realtime hash:

```text
realtime:{SYMBOL}
```

Expected fields:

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

History length is controlled by:

```text
HISTORY_LIMIT_MINUTES=360
```

Health and metrics:

```text
health:heartbeat:Engine
health:heartbeat:Streamer
system:metrics
```

Alert streams/channels:

```text
scanner_alerts       Redis Pub/Sub channel
telegram_alerts      Redis Stream and Pub/Sub channel
signal_analytics     Redis Stream
statistical_events   Redis Pub/Sub channel
```

Redis Pub/Sub is not durable. Redis Streams keep recent hydration/history data,
but they are capped with maxlen.

## Data Quality

`RedisStorage.get_context(symbol)` attaches:

```text
context["quality"]
```

The shared report checks realtime freshness, timestamp freshness, monotonic
history, minute gaps, core history length alignment, price availability, enough
history, and depth availability.

Usability is based on the recent working tail of timestamp history rather than
the full 360-minute Redis history. This lets the scanner recover after downtime
once fresh aligned data resumes. The current timestamp gap tolerance is
`150_000 ms`, which accounts for scan-loop latency across 100 symbols.

Normal scoring, super alerts, and statistical event detection skip unusable
contexts before calculating signals. Normal scoring also requires bid/ask depth
before applying the wash trading filter.

`/api/health-report` includes a `data_quality` summary with usable symbol count
and aggregated skip reasons.

For the current 100-symbol configuration, a healthy runtime should normally
show:

```text
symbols.configured=100
realtime.fresh_symbols=100
data_quality.usable_symbols=100
data_quality.skip_reasons={}
```

The current symbol list includes `TONUSDT`. If Bybit rejects it, the health
report can temporarily show `99/100` fresh/usable symbols until the symbol list
is corrected.

## BTC Impulse Alt Rotation

This research layer turns the `/alts-vs-btc` idea into stored historical data.
It watches for BTC impulse moves, stores the entry state of usable USDT alts,
then completes future outcomes so the project can later rank which alts
historically outperform after BTC starts moving.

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

Stored data:

```text
BTC event: timestamp, window, BTC change, BTC price, market regime, data quality
Alt outcome: entry price, entry excess return, volume ratio, 5m/15m/30m/60m returns, MFE/MAE
Basket: candidates, weights, basket returns, max drawdown, take-profit/stop flags
```

This layer simulates a spot basket only. It does not place orders.

## Alert Types

### Liquidation Alerts

Generated by `liquidation_alerts.py` from Bybit `allLiquidation.{symbol}` events.
The stream runs on the Bybit linear public WebSocket, separate from the spot
ticker/trade/orderbook stream.

Bybit field `S` is the liquidated position side:

```text
S=Buy   long liquidation
S=Sell  short liquidation
```

Default config:

```text
LIQUIDATION_ALERT_ENABLED=true
LIQUIDATION_STREAM_ENABLED=true
LIQUIDATION_WINDOW_MINUTES=5
LIQUIDATION_IMBALANCE_RATIO=3
LIQUIDATION_MIN_TOTAL_USD=10000
LIQUIDATION_MIN_PRICE_CHANGE_PCT=1
LIQUIDATION_COOLDOWN_MINUTES=15
```

Rules:

```text
BULLISH: short liquidations dominate long liquidations and price is up over 5m
BEARISH: long liquidations dominate short liquidations and price is down over 5m
```

Liquidation alerts publish to the dashboard and `signal_analytics`. They do not
go to Telegram.

### Liquidation AI

The liquidation statistical AI layer stores completed liquidation events in
SQLite and compares new events with historical outcomes. Each event snapshot
includes liquidation size, side/direction, price move, volume ratio, orderbook
depth, open interest fields when present, and optional CoinMarketCap context:

```text
market_cap
cmc_rank
volume_24h
percent_change_24h
circulating_supply
market_cap_bucket
```

Outcome windows:

```text
5m, 15m, 30m, 60m, 120m
```

Similarity search first uses strict filters:

```text
same symbol + same direction + same liquidation bucket
```

If the strict sample is small, it falls back to a broader peer group:

```text
same direction + liquidation bucket + market cap bucket + volume bucket + OI bucket
```

The decision engine returns `LONG`, `SHORT`, or `WATCH` from continuation and
mean-reversion probabilities. Telegram delivery for these decisions is separate
and disabled by default:

```text
LIQUIDATION_AI_TELEGRAM_ENABLED=false
LIQUIDATION_AI_MIN_CONFIDENCE=HIGH
LIQUIDATION_AI_MIN_SAMPLE_SIZE=50
CMC_CONTEXT_ENABLED=true
CMC_CONTEXT_TTL_SECONDS=300
CMC_API_KEY=
```

### Normal Scoring Alerts

Generated by `main.py::scan_symbol`.

Inputs:

- volume z-score;
- Bollinger squeeze;
- relative strength versus BTC;
- wash trading filter based on minute volume and orderbook depth.

Absorption is disabled in active scoring until real CVD history exists. The
normal score currently uses volume z-score, squeeze, and relative strength.

Normal scoring alerts are published to the dashboard and stored in
`signal_analytics`. They are not sent to Telegram.

### Super Alerts

Generated by `super_alerts.py`.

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
price move >= threshold from recent window high/low
AND volume_ratio_60m >= minimum
AND history timestamps are fresh, monotonic, and not gapped
AND Redis cooldown allows symbol/direction
```

Cooldown key:

```text
super_alert:last:{SYMBOL}:{direction}
```

Super alerts publish to the dashboard, are stored in `signal_analytics`, and are
the only alert type sent to Telegram.

### Statistical Events

Generated by `statistical_events.py` and persisted in SQLite.

Default config:

```text
STAT_EVENT_ENABLED=true
STAT_EVENT_MOVE_THRESHOLD_PCT=6
STAT_EVENT_VOLUME_RATIO_MIN=1.5
STAT_EVENT_COOLDOWN_MINUTES=60
EVENT_DB_PATH=data/events.db
```

Events are impulse detections in shadow mode. They do not replace normal alerts.
The engine stores events, tracks future outcomes, and rebuilds grouped stats for
pullback/bounce versus continuation probabilities.

SQLite tables:

```text
events
event_outcomes
event_stats_cache
```

`events` and `event_outcomes` also persist data-quality snapshots so historical
stats can distinguish clean signals from stale or incomplete market data. The
stored fields include usability, skip reasons, serialized quality JSON, history
point count, gap count, and freshness ages.

Outcome windows:

```text
5m
15m
30m
60m
120m
```

Outcome tracking uses `hist:timestamp:{SYMBOL}` to select post-event prices.
The dashboard displays 5m, 15m, 30m, and 60m outcomes for each event. The 120m
outcome remains stored for extended historical analysis.

The main Statistical Events card is simplified for fast reading:

```text
Before event: 15m / 30m move
After event: 5m / 15m / 30m / 60m result from event price
```

Historical edge and detailed metrics are available in the card's `Details`
section.

## Dashboard

The dashboard keeps four separate sections:

```text
Super Alerts
Liquidation Alerts
Statistical Events
Signals
```

Super Alerts keep the strongest visual accent. Statistical Events remain
prominent as the research/edge layer. Liquidation Alerts show 5m liquidation
pressure confirmed by price direction. Normal Signals are intentionally quieter
and capped to the top 8 cards so low-priority scanner output does not dominate
the first screen.

## Telegram

Required env vars:

```text
TELEGRAM_BOT_TOKEN
TELEGRAM_CHAT_ID
```

Delivery settings:

```text
TELEGRAM_SEND_MAX_ATTEMPTS=3
TELEGRAM_SEND_BACKOFF_SECONDS=2
```

Telegram sends only `type=super_alert`. It retries failed sends and respects
Telegram `429 retry_after` when present. The in-memory queue is still not durable.
Telegram alert enqueueing is disabled by default with:

```text
TELEGRAM_ALERTS_ENABLED=false
```

## API

Dashboard and health:

```text
GET /                     dashboard
GET /relative-strength    Alt Leaders vs BTC page
GET /alts-vs-btc          Alt Leaders vs BTC alias
GET /health               compact health
GET /health-report        HTML health report
GET /api/health-report    detailed health report
GET /api/recent-alerts
GET /api/recent-telegram-alerts
```

Relative strength:

```text
GET /api/relative-strength?window=15m&limit=25
```

BTC impulse alt rotation:

```text
GET /api/btc-impulse-events/recent?limit=50
```

Statistical events:

```text
GET /api/events/recent?limit=100
GET /api/stats?limit=500
```

Liquidation analytics:

```text
GET /api/liquidation-events/recent
GET /api/liquidation-decisions/recent
GET /api/liquidation-decision/{decision_id}/outcomes
GET /api/liquidation-decision-stats
GET /api/liquidation-bursts/recent
GET /api/liquidation-burst/{burst_id}
GET /api/liquidation-burst-stats
GET /api/liquidation-stats
```

Realtime dashboard WebSocket:

```text
WS /ws
```

## Setup

Install dependencies:

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Create your local environment file from the public template:

```bash
cp .env.example .env
```

Adjust `.env` only if you need non-default Redis, Telegram, CoinMarketCap, or
port settings. Bybit public spot WebSocket and public OHLCV can work without
private API credentials.

Start Redis before running the app.

Run:

```bash
.venv/bin/python -u main.py
```

Open:

```text
http://localhost:8020
```

Set `WEB_PORT` to use another port.

For a presentation-safe demo:

```bash
DEMO_MODE=true .venv/bin/python scripts/seed_demo_data.py --reset
DEMO_MODE=true .venv/bin/python -u main.py
```

## Verification

Run tests:

```powershell
python -m unittest test_storage.py test_history_loader.py test_super_alerts.py test_statistical_events.py test_btc_impulse_strategy.py
python -m unittest test_data_quality.py
python -m unittest test_liquidation_alerts.py test_stream.py
```

Compile key runtime files:

```powershell
python -m py_compile data_quality.py liquidation_alerts.py btc_impulse_strategy.py config.py storage.py history_loader.py data_stream.py super_alerts.py statistical_events.py main.py web_server.py
```

Check running app process:

```powershell
Get-CimInstance Win32_Process -Filter "name = 'python.exe'" |
  Where-Object { $_.CommandLine -match 'main\.py' } |
  Select-Object ProcessId,CommandLine
```

Check port:

```powershell
$port = if ($env:WEB_PORT) { $env:WEB_PORT } else { 8020 }
Get-NetTCPConnection -LocalPort $port -ErrorAction SilentlyContinue
```

Check Redis history:

```powershell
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

Check statistical event APIs:

```powershell
$port = if ($env:WEB_PORT) { $env:WEB_PORT } else { 8020 }
Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/events/recent?limit=10"
Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/stats?limit=20"
```

Check BTC impulse research API:

```powershell
$port = if ($env:WEB_PORT) { $env:WEB_PORT } else { 8020 }
Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/btc-impulse-events/recent?limit=10"
```

## Development Rules

- Treat `main.py` as the real orchestrator.
- Keep Redis history lists aligned by symbol.
- Always keep `hist:timestamp:{SYMBOL}` in sync with price/volume history.
- Keep BTC impulse tables simulation-only until order execution is explicitly designed.
- Do not run multiple app instances on the same `WEB_PORT` value.
- After stream/storage changes, restart the app and wait at least one scan cycle.
- Check `last_update` and `hist:timestamp` values; they must be Unix epoch milliseconds.
- Do not use `Squeeze` alone as a buy/sell signal. It is a setup signal.
- Keep `data/events.db` as runtime state unless the task explicitly requires database migration or reset.
