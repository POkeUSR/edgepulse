# Hackathon Pitch

## One-Line Pitch

Real-time crypto market scanner for Bybit that detects high-priority spot moves,
liquidation pressure, and historical event outcomes to help traders find
actionable setups faster.

## 20-Second Pitch

Traders cannot monitor dozens of crypto pairs at once. This application watches
Bybit in real time, detects strong price moves, checks volume and liquidation
pressure, and compares events with historical outcomes. The result is not a
magic BUY/SELL button, but a structured decision-support dashboard: what
happened, why it matters, and how similar events behaved before.

## Demo Flow: 3-5 Minutes

### 1. Problem

Crypto moves fast. A trader watching only a few charts can miss the strongest
opportunities across the market. The scanner solves this by monitoring many
symbols continuously and surfacing only high-priority events.

Show the dashboard sections:

- Super Alerts
- Liquidation Alerts
- Statistical Events
- Liquidation AI
- Signals

### 2. Real-Time Monitoring

The system receives live Bybit market data, stores current state and rolling
history in Redis, then runs the signal pipeline once per minute. SQLite stores
statistical events and their outcomes.

Talk track:

> This is not a static screener. It is a runtime pipeline: WebSocket data to
> Redis, signal engine, statistical event store, and dashboard.

### 3. Strong Market Signal

Show a Super Alert, for example:

```text
XRPUSDT
UP +6.4%
Window: 15m
Volume: 2.7x
Reference price: 0.6035
Current price: 0.6421
```

Talk track:

> The scanner found a sharp move from a recent local level. The signal is only
> promoted after volume confirmation, fresh timestamp history, and cooldown
> checks. This is a high-priority reason to open the chart and evaluate a setup.

### 4. Liquidation Context

Show a Liquidation Alert:

```text
SOLUSDT
BULLISH
Short liquidations: $142k
Long liquidations: $18k
Imbalance: 7.8x
Price change 5m: +2.4%
```

Talk track:

> Liquidations are context, not a standalone trade command. If short
> liquidations dominate while price moves up, the market may be in a short
> squeeze. If long liquidations dominate while price moves down, it may be a
> flush.

### 5. Historical Outcomes

Show Statistical Events:

```text
Before event:
15m move: +6.1%
30m move: +8.4%

After event:
5m: +0.8%
15m: +1.9%
30m: +3.2%
60m: +4.1%
```

Talk track:

> Every major impulse can be stored as an event. The system later measures what
> happened after 5, 15, 30, 60, and 120 minutes. That turns alerts into a
> research layer with real outcome tracking.

### 6. Decision Support

Show Liquidation AI:

```text
Symbol: SOLUSDT
Direction: SHORT_SQUEEZE
Total liquidation: $160k
Continuation: 68%
Mean reversion: 21%
Signal: LONG
Confidence: HIGH
Sample: 83
```

Talk track:

> The system compares the new event with historical groups and returns LONG,
> SHORT, or WATCH. If sample size is low or the edge is weak, the answer is
> WATCH. The trader sees evidence, confidence, and risk context before making a
> decision.

### 7. Final Close

> The value is speed plus context. The scanner filters market noise, explains
> why an event matters, and shows how similar events behaved before. It is a
> real-time decision-support layer for finding trade setups, not an automated
> trading bot.

## Timing

```text
0:00 - 0:20  Pitch
0:20 - 0:50  Problem
0:50 - 1:30  Real-time monitoring
1:30 - 2:15  Super Alert
2:15 - 3:00  Liquidation context
3:00 - 4:00  Statistical outcomes
4:00 - 4:40  Decision support
4:40 - 5:00  Final close
```

## Risk Answer

> We intentionally do not make this an auto-trading system. In crypto, a signal
> without risk management is dangerous. The product shows evidence and
> probabilities; the trader still controls execution and risk.
