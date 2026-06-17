# Demo Runbook

This file is the checklist for presenting the hackathon dashboard.

## Goal

Show the first screen as a decision-support system:

```text
There is a market event.
Here is the symbol.
Here is the direction.
Here is why it matters.
Here is what historical statistics say.
Here is the final state: LONG / SHORT / WATCH.
```

## Start Demo Mode

From the project root:

```bash
cd /home/alex/dev/liquidator
DEMO_MODE=true .venv/bin/python scripts/seed_demo_data.py --reset
DEMO_MODE=true .venv/bin/python -u main.py
```

Open:

```text
http://localhost:8020
```

## Check Readiness

In a second terminal:

```bash
cd /home/alex/dev/liquidator
.venv/bin/python scripts/demo_check.py
```

Expected final line:

```text
READY: demo dashboard is ready for presentation.
```

## What To Show

First screen:

- `Market Event Now`
- main symbol, for example `XRPUSDT`
- direction, for example `UP +6.4%`
- `Why It Matters`
- `Decision Support`
- `Historical Edge`
- `Liquidation Context`

Then scroll to the existing sections:

- `Super Alerts`
- `Liquidation Alerts`
- `Statistical Events`
- `Liquidation AI`
- `Signals`

## Demo Talk Track

Use this short explanation:

> The scanner found a strong XRPUSDT move: price is up 6.4% from the reference
> level, volume is 2.7 times above baseline, and the event happened inside the
> 15-minute window. The system does not blindly say buy. It checks historical
> outcomes and liquidation context, then returns LONG, SHORT, or WATCH.

If the screen shows `WATCH`:

> WATCH is intentional. It means the event is important, but historical sample
> size is still too small for a confident trading decision. The system avoids
> false confidence.

If the liquidation context shows:

```text
SUIUSDT BEARISH
Total: $140.0K
Imbalance: 6.4x
5m Move: -2.20%
```

Say:

> The system shows bearish liquidation pressure on SUIUSDT. Long positions are
> being forced out, and price confirms the move down. This is market pressure
> context, not an automatic short signal.

## Switch Back To Live Mode

Stop the app with `Ctrl+C`, then run without `DEMO_MODE=true`:

```bash
cd /home/alex/dev/liquidator
.venv/bin/python -u main.py
```

Optional explicit form:

```bash
DEMO_MODE=false .venv/bin/python -u main.py
```

Check:

```bash
curl http://127.0.0.1:8020/health
```

Expected:

```json
"demo_mode": false
```

## If Something Fails

Port busy:

- stop the old `main.py` process;
- start the demo command again.

No demo data:

```bash
DEMO_MODE=true .venv/bin/python scripts/seed_demo_data.py --reset
```

Presentation endpoint missing:

- the server is running old code;
- restart `main.py`.

Redis unavailable:

- start Redis;
- run `scripts/demo_check.py` again.
