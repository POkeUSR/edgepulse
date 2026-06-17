# EdgePulse Strategy Spec

## Summary

EdgePulse is an AI strategy agent layer for crypto markets. It monitors 100
crypto pairs in real time, detects high-priority market events, explains the
evidence, and returns a transparent strategy decision:

```text
LONG
SHORT
WATCH
```

For BNB Hack, the current submission target is:

```text
Track 2: Strategy Skills
```

The current implementation is a decision-support and strategy layer. It does
not execute trades on-chain yet. The Track 1 roadmap is to connect approved
decisions to Trust Wallet Agent Kit for local signing and BNB Chain execution
with strict risk limits.

## Strategy Objective

The strategy is designed to answer one question:

```text
Is this market event strong enough, explainable enough, and statistically
supported enough to consider action?
```

The strategy must be allowed to return `WATCH`. Refusing to trade when evidence
is weak is part of the risk model.

## Inputs

### Market Data

Required:

- symbol;
- current price;
- rolling price history;
- rolling high/low/close history;
- rolling volume history;
- timestamp history;
- orderbook bid depth;
- orderbook ask depth;
- open interest when available.

Current runtime source:

```text
Bybit spot WebSocket + Redis rolling history
```

BNB Hack / Track 2 target source:

```text
CoinMarketCap Agent Hub / CMC-powered market data
```

### Liquidation Context

Required when available:

- long liquidation USD over 5 minutes;
- short liquidation USD over 5 minutes;
- total liquidation USD;
- liquidation imbalance ratio;
- price change during liquidation window;
- liquidation direction.

Interpretation:

```text
SHORT_SQUEEZE context:
short liquidations dominate and price confirms upward pressure

LONG_FLUSH context:
long liquidations dominate and price confirms downward pressure
```

Liquidations are context. They are not an automatic command to trade.

### Historical Outcomes

Each detected event is stored and evaluated after:

```text
5m
15m
30m
60m
120m
```

Outcome fields include:

- future return;
- max favorable excursion;
- max adverse excursion;
- pullback or bounce;
- completed timestamp.

## Event Detection

EdgePulse creates a statistical impulse event when:

```text
abs(price_change_15m) >= STAT_EVENT_MOVE_THRESHOLD_PCT
OR
abs(price_change_30m) >= STAT_EVENT_MOVE_THRESHOLD_PCT
```

and:

```text
volume_ratio_60m >= STAT_EVENT_VOLUME_RATIO_MIN
```

Current defaults:

```text
STAT_EVENT_MOVE_THRESHOLD_PCT=6
STAT_EVENT_VOLUME_RATIO_MIN=1.5
STAT_EVENT_COOLDOWN_MINUTES=60
```

Directions:

```text
UP_IMPULSE
DOWN_IMPULSE
```

Cooldown:

```text
same symbol + same direction cannot create another event inside cooldown
```

## Feature Buckets

Completed events are grouped by:

```text
direction
volume_bucket
vwap_bucket
oi_bucket
oi_price_regime
```

These groups are used to estimate whether similar events historically favored
continuation or mean reversion.

## Statistical Edge

For each group, EdgePulse calculates:

- sample size;
- continuation probabilities;
- pullback / bounce probabilities;
- average return after 30m, 60m, and 120m;
- median return after 30m, 60m, and 120m;
- average max adverse move over 60m;
- average max favorable move over 60m;
- bias;
- confidence.

Confidence levels:

```text
sample_size >= 100 -> STRONG
sample_size >= 50  -> HIGH
sample_size >= 20  -> MEDIUM
sample_size < 20   -> LOW
```

If sample size is below 20, the bias is:

```text
LOW_SAMPLE
```

## Decision Rules

### WATCH

Return `WATCH` when any of these are true:

- no high-priority market event exists;
- data quality is not usable;
- historical sample size is below the minimum threshold;
- continuation and mean-reversion probabilities are inconclusive;
- liquidation context conflicts with price action;
- risk filters reject action.

Current demo example:

```text
XRPUSDT moved up 6.4% with 2.7x volume,
but historical sample size is low,
so the decision is WATCH.
```

### LONG

Return `LONG` when all are true:

- event direction supports upward continuation;
- volume confirms the move;
- historical group has enough sample size;
- continuation probability is above threshold;
- average / median returns support the direction;
- max adverse move is acceptable;
- liquidation context does not contradict the trade;
- risk guardrails pass.

Example interpretation:

```text
SHORT_SQUEEZE continuation -> LONG
```

### SHORT

Return `SHORT` when all are true:

- event direction supports downward continuation;
- volume confirms the move;
- historical group has enough sample size;
- continuation probability is above threshold;
- average / median returns support the direction;
- max adverse move is acceptable;
- liquidation context does not contradict the trade;
- risk guardrails pass.

Example interpretation:

```text
LONG_FLUSH continuation -> SHORT
```

## Risk Rules

The strategy must never force a trade.

Minimum risk rules:

- `WATCH` if sample size is too low;
- `WATCH` if confidence is low;
- `WATCH` if market data is stale;
- `WATCH` if timestamp history has gaps;
- `WATCH` if orderbook depth is missing for depth-sensitive checks;
- `WATCH` if historical edge is inconclusive;
- `WATCH` if expected reward/risk is weak.

Future Track 1 execution guardrails:

- eligible token allowlist;
- maximum position size per trade;
- maximum daily loss;
- maximum drawdown;
- maximum slippage;
- minimum confidence;
- minimum historical sample size;
- no execution on `WATCH`;
- local signing through Trust Wallet Agent Kit.

## Backtest Procedure

To backtest the strategy:

1. Replay historical market data in timestamp order.
2. Build the same rolling context used by the live scanner.
3. Detect impulse events using the event rules.
4. Store each event snapshot.
5. Calculate outcomes after 5, 15, 30, 60, and 120 minutes.
6. Group completed events by feature buckets.
7. Rebuild cached probabilities.
8. Evaluate decisions using only data available before each event.
9. Score results by:
   - win rate;
   - average return;
   - median return;
   - max adverse excursion;
   - max favorable excursion;
   - drawdown;
   - number of `WATCH` decisions.

Important:

```text
Future outcome data must never be used at decision time.
```

## Current Demo Scenario

The demo seed creates:

```text
XRPUSDT super alert:
UP +6.4%
15m window
2.7x volume
decision: WATCH
reason: insufficient history
```

Liquidation context example:

```text
SUIUSDT BEARISH
total liquidation: $140K
imbalance: 6.4x
5m price move: -2.20%
```

Interpretation:

```text
Long positions are being forced out while price confirms downward pressure.
This is market context, not an automatic short.
```

## CMC Skill Packaging

For Track 2, EdgePulse can be packaged as a CoinMarketCap-powered Strategy Skill
with this interface:

Input:

```json
{
  "symbol": "XRPUSDT",
  "market_context": {},
  "price_history": [],
  "volume_history": [],
  "liquidation_context": {},
  "historical_stats": {}
}
```

Output:

```json
{
  "signal": "WATCH",
  "confidence": "LOW",
  "mode": "INSUFFICIENT_HISTORY",
  "reasoning": [
    "Price moved 6.4% up from reference.",
    "Volume is 2.7x above baseline.",
    "Historical sample size is too small."
  ],
  "risk_notes": [
    "No autonomous execution.",
    "Wait for stronger historical edge."
  ]
}
```

## Track 1 Roadmap

The same decision object can become the policy layer for autonomous execution:

```text
CMC Agent Hub data
  -> EdgePulse decision
  -> risk guardrails
  -> Trust Wallet Agent Kit local signing
  -> BNB Chain transaction
  -> outcome tracking
```

Execution should only happen when:

```text
signal in LONG / SHORT
confidence >= configured minimum
sample_size >= configured minimum
token is eligible
slippage <= limit
daily drawdown <= limit
```

`WATCH` means no transaction.
