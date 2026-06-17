# Hackathon Pitch

## BNB Hack Positioning

Recommended submission track:

```text
Track 2: Strategy Skills
```

Current project fit:

- A market-reading strategy layer that turns CEX/derivatives/liquidation data
  into a backtestable decision-support spec.
- No autonomous on-chain execution yet, so Track 1 is a roadmap unless TWAK/BNB
  execution is added before submission.
- Strong angle for `Best Use of Agent Hub`: the system is designed around
  agent-readable market context, historical outcomes, and strategy decisions.

Project name for this hackathon:

```text
EdgePulse Strategy Agent
```

Hackathon one-liner:

> EdgePulse is an AI trading strategy agent that converts live market impulses,
> liquidation pressure, and historical outcomes into a clear LONG / SHORT /
> WATCH strategy decision for BNB Chain traders.

BNB Hack framing:

> The hackathon is about AI trading agents. Our agent focuses on the decision
> layer: it reads market context, explains why an event matters, checks
> historical outcomes, and returns an auditable strategy decision. For Track 2,
> this becomes a CMC Skill-style strategy spec. For Track 1, the next step is to
> route approved decisions into Trust Wallet Agent Kit with user-defined
> guardrails.

## BNB Hack 60-Second Pitch

> Crypto agents should not blindly trade because a chart moved. They need market
> context, historical evidence, and risk-aware guardrails. EdgePulse is a
> strategy agent that scans crypto markets for high-priority events, explains
> the evidence behind each event, and turns it into a LONG, SHORT, or WATCH
> decision.
>
> The system detects strong price impulses, volume confirmation, liquidation
> pressure, and historical outcomes after similar events. The important part is
> that WATCH is a valid output: if sample size is low or the edge is weak, the
> agent refuses to create false confidence.
>
> For the BNB Hack, this maps naturally to Track 2 as a Strategy Skill powered
> by CoinMarketCap-style market data. The same decision object can later become
> the policy layer for a Track 1 autonomous agent: CMC data in, EdgePulse
> decision logic, TWAK local signing, and BNB Chain execution inside strict
> limits.

## BNB Hack Demo Flow

### 1. Open Market Event Now

Show:

```text
Market Event Now
XRPUSDT
UP +6.4%
Volume 2.7x
Window 15m
Decision Support: WATCH
```

Say:

> The first screen answers the core agent question: is there an event worth
> acting on? Here the agent detects XRPUSDT moving up 6.4% with 2.7x volume in a
> 15-minute window.

### 2. Explain Why It Matters

Show:

```text
Why It Matters
Price moved 6.4% up from reference.
Volume is 2.7x above baseline.
Move happened inside the 15m event window.
Liquidation pressure is available as market context.
```

Say:

> This is not a black-box signal. The agent exposes its evidence: price move,
> volume confirmation, event window, and liquidation context.

### 3. Show Decision Support

Show:

```text
Decision Support
WATCH
Confidence LOW
Mode INSUFFICIENT_HISTORY
```

Say:

> WATCH is intentional. If the historical sample is too small, the strategy does
> not force a trade. This is important for autonomous agents because refusing to
> trade is part of risk management.

### 4. Show Historical Edge

Show:

```text
Historical Edge
Continuation
Mean Reversion
Sample
After 60m
```

Say:

> Every event is stored and evaluated after 5, 15, 30, 60, and 120 minutes.
> Over time, this becomes the historical edge database behind the strategy
> Skill.

### 5. Show Liquidation Context

Show:

```text
SUIUSDT BEARISH
Total: $140.0K
Imbalance: 6.4x
5m Move: -2.20%
```

Say:

> The agent also reads liquidation pressure. Here long positions are being
> forced out while price confirms the move down. This is context for the
> strategy, not an automatic short.

### 6. Connect To BNB Chain

Say:

> In Track 2, this is submitted as a backtestable Strategy Skill: market event
> in, strategy decision out. For Track 1, the same decision object can feed TWAK:
> only trade eligible BNB Chain assets, enforce token allowlists, per-trade
> limits, daily loss limits, slippage caps, and local self-custody signing.

## BNB Hack Track 1 Roadmap

If asked how this becomes an autonomous trading agent:

```text
CMC Agent Hub data
  -> EdgePulse strategy decision
  -> risk guardrails
  -> TWAK local signing
  -> BNB Chain transaction
  -> outcome tracking
```

Guardrails:

- eligible-token allowlist from the competition list;
- max position size per trade;
- max daily drawdown;
- max slippage;
- minimum confidence;
- minimum historical sample size;
- WATCH means no transaction;
- all signing stays local through TWAK.

Do not claim this is already fully implemented unless TWAK execution is added.

## BNB Hack Video Script: 45-60 Seconds

Use this script for the demo video. Show the dashboard while speaking.

### 0:00-0:07 — Open Dashboard

Show:

```text
Market Event Now
DEMO MODE
```

Say:

> This is EdgePulse, an AI trading strategy agent for crypto markets. It is built
> for the BNB Hack as a strategy layer that turns market events into clear LONG,
> SHORT, or WATCH decisions.

### 0:07-0:20 — Main Market Event

Show:

```text
XRPUSDT
UP +6.4%
Volume 2.7x
Window 15m
```

Say:

> The agent immediately surfaces the main market event. Here XRPUSDT moved up
> 6.4% in a 15-minute window, with volume 2.7 times above the recent baseline.
> This is the kind of event a trader or autonomous agent should not miss.

### 0:20-0:32 — Evidence, Not Black Box

Show:

```text
Why It Matters
Price moved 6.4% up from reference.
Volume is 2.7x above baseline.
Liquidation pressure is available.
```

Say:

> The important part is explainability. EdgePulse does not output a black-box
> signal. It shows the evidence: price impulse, volume confirmation, event
> window, and liquidation context.

### 0:32-0:43 — Decision Support

Show:

```text
Decision Support
WATCH
Confidence LOW
Mode INSUFFICIENT_HISTORY
```

Say:

> The decision is WATCH because the historical sample is still too small. This
> is intentional. For trading agents, refusing to trade when evidence is weak is
> part of risk management.

### 0:43-0:53 — Historical Edge And Liquidations

Show:

```text
Historical Edge
Liquidation Context
SUIUSDT BEARISH
Total $140K
Imbalance 6.4x
```

Say:

> Every event is stored and evaluated after 5, 15, 30, 60, and 120 minutes.
> Over time, this builds the historical edge database behind the strategy. The
> agent also reads liquidation pressure as market context, not as an automatic
> trade.

### 0:53-1:00 — BNB Hack Fit

Say:

> For Track 2, EdgePulse can be submitted as a CoinMarketCap-powered Strategy
> Skill: market data in, strategy decision out. The next step for Track 1 is
> connecting approved decisions to Trust Wallet Agent Kit for local signing and
> BNB Chain execution with strict guardrails.

## BNB Hack Video Script: Russian Version

Use this if the presentation video is in Russian.

> Это EdgePulse, AI-агент для торговых стратегий на крипторынке. Для BNB Hack
> мы позиционируем его как strategy layer: система превращает рыночные события
> в понятное решение LONG, SHORT или WATCH.
>
> На первом экране агент сразу показывает главное событие: XRPUSDT вырос на
> 6.4% за 15 минут, а объем был в 2.7 раза выше обычного. Это событие, которое
> трейдер или автономный агент не должен пропустить.
>
> Важно, что это не black-box сигнал. EdgePulse объясняет, почему событие важно:
> движение цены, подтверждение объемом, короткое временное окно и ликвидационный
> контекст.
>
> Сейчас решение — WATCH, потому что историческая выборка еще маленькая. Это
> правильное поведение для торгового агента: если данных недостаточно, лучше не
> торговать, чем создавать ложную уверенность.
>
> Каждое событие сохраняется, и система отслеживает результат через 5, 15, 30,
> 60 и 120 минут. Так постепенно строится база historical edge. Ликвидации
> используются как рыночный контекст, а не как автоматическая команда открыть
> сделку.
>
> Для Track 2 EdgePulse можно подать как CoinMarketCap-powered Strategy Skill:
> рыночные данные на входе, торговое решение на выходе. Следующий шаг для Track
> 1 — подключить Trust Wallet Agent Kit, чтобы подтвержденные решения исполнялись
> на BNB Chain через локальную подпись и строгие ограничения риска.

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

If the presentation screen shows the current bearish demo context, use:

```text
SUIUSDT
BEARISH
Total liquidation: $140.0K
Imbalance: 6.4x
Price change 5m: -2.20%
Price: 2.995
```

Talk track:

> Liquidations are context, not a standalone trade command. If short
> liquidations dominate while price moves up, the market may be in a short
> squeeze. If long liquidations dominate while price moves down, it may be a
> flush.

For the SUIUSDT bearish example:

> Here the system shows bearish liquidation pressure on SUIUSDT. Total
> liquidations are about 140 thousand dollars, the imbalance is 6.4 times, and
> price is already down 2.2% over five minutes. In simple terms, long positions
> are being forced out while price confirms the move down. We treat this as
> market pressure context, not as an automatic short signal.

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
