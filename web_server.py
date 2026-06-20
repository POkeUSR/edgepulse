import asyncio
import json
import time
import base64
import binascii
import html
import re
import socket
from pathlib import Path
from fastapi import FastAPI, WebSocket, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
import redis.asyncio as redis
import ccxt
import aiohttp
from event_store import EventStore
from data_quality import assess_context_quality
from liquidation_decision import decide_liquidation_signal
from relative_strength import build_relative_strength
from config import (
    REDIS_HOST,
    REDIS_PORT,
    REDIS_DB,
    REDIS_PASSWORD,
    BYBIT_API_KEY,
    BYBIT_API_SECRET,
    BYBIT_TESTNET,
    OPENAI_API_KEY,
    OPENAI_VISUAL_MODEL,
    LIQUIDATION_DECISION_WINDOW_MINUTES,
    WEB_PORT,
    DEMO_MODE,
    logger,
)
from monitor import SystemMonitor
from config import SYMBOLS

app = FastAPI()
SCREENSHOT_ROOT = Path("screenshots")
VISUAL_TIMEFRAMES = ("5m", "15m", "1h")
TRADER_DESCRIPTION_FILE = Path("trader.txt")
SYMBOLS_DESCRIPTION_FILE = Path("symbols.txt")
TRADER_DESCRIPTION_LANGUAGES = {
    "en": ("English", Path("trader.txt")),
    "de": ("Deutsch", Path("trader_de.txt")),
    "ru": ("Russian", Path("trader_ru.txt")),
    "zh": ("中文", Path("trader_zh.txt")),
    "vi": ("Tiếng Việt", Path("trader_vi.txt")),
}

# Redis connection
redis_client = redis.Redis(
    host=REDIS_HOST,
    port=REDIS_PORT,
    db=REDIS_DB,
    password=REDIS_PASSWORD,
    decode_responses=True,
)

monitor = SystemMonitor()
event_store = EventStore()
exchange = ccxt.bybit(
    {
        "apiKey": BYBIT_API_KEY,
        "secret": BYBIT_API_SECRET,
        "enableRateLimit": True,
        "testnet": BYBIT_TESTNET,
    }
)
app.mount("/screenshots", StaticFiles(directory=SCREENSHOT_ROOT), name="screenshots")

# Active WebSocket connections
connections = set()


def safe_symbol(symbol: str) -> str:
    """Normalize user-provided symbol for folder names and prompts."""
    cleaned = re.sub(r"[^A-Z0-9_:-]", "", symbol.upper().strip())
    return cleaned.replace(":", "_")


def decode_png_data_url(data_url: str) -> bytes:
    if not data_url.startswith("data:image/png;base64,"):
        raise ValueError("Only PNG screenshots are accepted")
    try:
        return base64.b64decode(data_url.split(",", 1)[1], validate=True)
    except binascii.Error as exc:
        raise ValueError("Invalid PNG payload") from exc


async def analyze_chart_screenshots(symbol: str, images: dict) -> dict:
    if not OPENAI_API_KEY:
        raise RuntimeError("OPENAI_API_KEY is not configured")

    content = [
        {
            "type": "input_text",
            "text": (
                "Analyze TradingView screenshots for a spot crypto scanner alert. "
                "The screenshots are 5m, 15m, and 1h timeframes for the same symbol. "
                "Do not provide financial advice. Act as a chart structure analyst. "
                "Return valid compact JSON only. Do not wrap it in markdown. Use keys: symbol, visual_status "
                "(CONFIRMED|WAIT|REJECTED), entry_quality (A|B|C), risk "
                "(LOW|MEDIUM|HIGH), trend_5m, trend_15m, trend_1h, reasons, "
                "invalid_if, next_action, summary_ru, summary_en. "
                "summary_ru must be a clear Russian explanation for a spot trader. "
                "summary_en must contain the same meaning in English. "
                "Keep reasons as a short array of concrete observations."
            ),
        }
    ]
    for timeframe in VISUAL_TIMEFRAMES:
        content.append(
            {"type": "input_text", "text": f"{symbol} {timeframe} screenshot"}
        )
        content.append({"type": "input_image", "image_url": images[timeframe]})

    payload = {
        "model": OPENAI_VISUAL_MODEL,
        "input": [{"role": "user", "content": content}],
        "temperature": 0.1,
        "max_output_tokens": 1200,
    }

    timeout = aiohttp.ClientTimeout(total=60)
    connector = aiohttp.TCPConnector(
        resolver=aiohttp.ThreadedResolver(), family=socket.AF_INET
    )
    response_data = None
    async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
        for attempt in range(1, 4):
            async with session.post(
                "https://api.openai.com/v1/responses",
                headers={
                    "Authorization": f"Bearer {OPENAI_API_KEY}",
                    "Content-Type": "application/json",
                },
                json=payload,
            ) as response:
                response_data = await response.json(content_type=None)
                if response.status < 400:
                    break

                message = response_data.get("error", {}).get(
                    "message", str(response_data)
                )
                request_id = response.headers.get("x-request-id") or response_data.get(
                    "request_id", ""
                )
                is_retryable = response.status in {429, 500, 502, 503, 504}
                logger.warning(
                    f"OpenAI visual request failed attempt={attempt} "
                    f"status={response.status} request_id={request_id}: {message}"
                )
                if not is_retryable or attempt == 3:
                    raise RuntimeError(
                        f"OpenAI API error {response.status}: {message}"
                        + (f" request_id={request_id}" if request_id else "")
                    )
                await asyncio.sleep(1.5 * attempt)

    text_parts = []
    for item in response_data.get("output", []):
        for part in item.get("content", []):
            if part.get("type") == "output_text":
                text_parts.append(part.get("text", ""))

    result_text = "\n".join(text_parts).strip()
    return {
        "model": OPENAI_VISUAL_MODEL,
        "analysis": result_text,
        "raw_id": response_data.get("id"),
    }


async def broadcast(message: str):
    """Broadcast message to all connected WebSocket clients."""
    disconnected = set()
    for ws in connections:
        try:
            await ws.send_text(message)
        except Exception as e:
            logger.warning(f"Failed to send to client: {e}")
            disconnected.add(ws)
    connections.difference_update(disconnected)


async def pubsub_listener():
    """Listen to Redis Pub/Sub channel and broadcast messages."""
    pubsub = redis_client.pubsub()
    await pubsub.subscribe("scanner_alerts", "telegram_alerts", "statistical_events")
    logger.info(
        "Web server subscribed to scanner_alerts, telegram_alerts, and statistical_events channels"
    )
    try:
        async for message in pubsub.listen():
            if message["type"] == "message":
                logger.info(f"Broadcasting alert: {message['data'][:100]}...")
                await broadcast(message["data"])
    except Exception as e:
        logger.error(f"PubSub listener error: {e}")


async def get_current_prices():
    """Get current prices for all symbols from Redis."""
    prices = {}
    for symbol in SYMBOLS:
        try:
            realtime = await monitor.redis.hgetall(f"realtime:{symbol}")
            price = realtime.get("last_price")
            if price:
                prices[symbol] = float(price)
        except Exception as e:
            logger.debug(f"Error getting price for {symbol}: {e}")
    return prices


def parse_realtime_hash(values: dict) -> dict:
    numeric_fields = {
        "last_price",
        "bid_depth",
        "ask_depth",
        "minute_vol",
        "total_cvd",
        "liquidations",
        "liquidation_update",
        "open_interest",
        "last_update",
        "open_interest_update",
    }
    parsed = {}
    for key, value in values.items():
        if key in numeric_fields:
            try:
                parsed[key] = float(value)
            except (TypeError, ValueError):
                parsed[key] = 0.0
        else:
            parsed[key] = value
    return parsed


def parse_float_list(values: list) -> list[float]:
    parsed = []
    for value in values:
        try:
            parsed.append(float(value))
        except (TypeError, ValueError):
            parsed.append(0.0)
    return parsed


async def fetch_relative_strength_contexts(symbols: list[str]) -> dict:
    """Read the Redis history needed by the relative strength page in one batch."""
    contexts = {}
    async with redis_client.pipeline() as pipe:
        for symbol in symbols:
            pipe.hgetall(f"realtime:{symbol}")
            pipe.lrange(f"hist:timestamp:{symbol}", 0, -1)
            pipe.lrange(f"hist:price:{symbol}", 0, -1)
            pipe.lrange(f"hist:close:{symbol}", 0, -1)
            pipe.lrange(f"hist:vol:{symbol}", 0, -1)
        results = await pipe.execute()

    for index, symbol in enumerate(symbols):
        offset = index * 5
        realtime = parse_realtime_hash(results[offset] or {})
        timestamps = parse_float_list(results[offset + 1] or [])
        prices = parse_float_list(results[offset + 2] or [])
        closes = parse_float_list(results[offset + 3] or [])
        volumes = parse_float_list(results[offset + 4] or [])
        contexts[symbol] = {
            "realtime": realtime,
            "timestamps": timestamps,
            "prices": closes or prices,
            "volumes": volumes,
        }
    return contexts


async def build_health_report():
    """Build a scanner readiness and runtime health report."""
    now = time.time()
    report = {
        "generated_at": now,
        "overall_status": "OK",
        "demo_mode": DEMO_MODE,
        "checks": {},
        "metrics": {},
        "symbols": {
            "configured": len(SYMBOLS),
            "unique": len(set(SYMBOLS)),
            "duplicates": sorted(
                {symbol for symbol in SYMBOLS if SYMBOLS.count(symbol) > 1}
            ),
        },
        "redis": {},
        "realtime": {},
        "data_quality": {},
        "websocket_clients": len(connections),
        "recommendations": [],
    }

    try:
        await redis_client.ping()
        report["redis"]["status"] = "OK"
    except Exception as e:
        report["redis"]["status"] = "FAIL"
        report["redis"]["error"] = str(e)
        report["overall_status"] = "FAIL"

    heartbeats = await monitor.get_all_heartbeats()
    metrics = await monitor.get_all_metrics()
    report["heartbeats"] = heartbeats
    report["metrics"] = metrics

    for process_name in ("Streamer", "Engine"):
        timestamp = heartbeats.get(process_name)
        age = now - timestamp if timestamp else None
        ok = age is not None and age < 120
        report["checks"][process_name.lower()] = {
            "status": "OK" if ok else "FAIL",
            "age_seconds": round(age, 2) if age is not None else None,
        }
        if not ok:
            report["overall_status"] = "FAIL"
            report["recommendations"].append(
                f"{process_name} heartbeat is stale or missing."
            )

    loop_latency = float(metrics.get("loop_latency_ms", 0) or 0)
    msgs_per_sec = float(metrics.get("msgs_per_sec", 0) or 0)
    report["checks"]["loop_latency"] = {
        "status": "OK" if loop_latency < 10000 else "WARN",
        "value_ms": loop_latency,
    }
    report["checks"]["messages"] = {
        "status": "OK" if msgs_per_sec > 0 else "WARN",
        "msgs_per_sec": msgs_per_sec,
    }
    if loop_latency >= 10000:
        report["overall_status"] = (
            "WARN" if report["overall_status"] == "OK" else report["overall_status"]
        )
        report["recommendations"].append(
            "loop_latency_ms is high for realtime scanning."
        )

    fresh_count = 0
    stale_symbols = []
    missing_symbols = []
    usable_symbols = 0
    quality_skip_reasons = {}
    for symbol in SYMBOLS:
        async with redis_client.pipeline() as pipe:
            pipe.hgetall(f"realtime:{symbol}")
            pipe.lrange(f"hist:price:{symbol}", 0, -1)
            pipe.lrange(f"hist:vol:{symbol}", 0, -1)
            pipe.lrange(f"hist:timestamp:{symbol}", 0, -1)
            realtime, prices, volumes, timestamps = await pipe.execute()

        last_update = float(realtime.get("last_update", 0) or 0)
        if last_update > 1_000_000_000_000:
            last_update = last_update / 1000
        age = now - last_update if last_update else None
        if age is None:
            missing_symbols.append(symbol)
        elif age < 180:
            fresh_count += 1
        else:
            stale_symbols.append(symbol)

        quality = assess_context_quality(
            symbol,
            {
                "realtime": realtime,
                "prices": prices,
                "volumes": volumes,
                "timestamps": timestamps,
            },
            now_ms=now * 1000,
        )
        if quality["is_usable"]:
            usable_symbols += 1
        for reason in quality["skip_reasons"]:
            quality_skip_reasons[reason] = quality_skip_reasons.get(reason, 0) + 1

    report["realtime"] = {
        "fresh_symbols": fresh_count,
        "missing_symbols": missing_symbols,
        "stale_symbols": stale_symbols,
        "fresh_ratio": round(fresh_count / len(SYMBOLS), 3) if SYMBOLS else 0,
    }
    report["data_quality"] = {
        "usable_symbols": usable_symbols,
        "usable_ratio": round(usable_symbols / len(SYMBOLS), 3) if SYMBOLS else 0,
        "skip_reasons": quality_skip_reasons,
    }
    if fresh_count < max(1, int(len(SYMBOLS) * 0.7)):
        report["overall_status"] = (
            "WARN" if report["overall_status"] == "OK" else report["overall_status"]
        )
        report["recommendations"].append(
            "Less than 70% of symbols have fresh realtime data."
        )
    if usable_symbols < max(1, int(len(SYMBOLS) * 0.7)):
        report["overall_status"] = (
            "WARN" if report["overall_status"] == "OK" else report["overall_status"]
        )
        report["recommendations"].append(
            "Less than 70% of symbols pass data-quality checks."
        )

    if DEMO_MODE and report["overall_status"] != "OK":
        report["live_runtime_status"] = report["overall_status"]
        report["overall_status"] = "OK"
        report["demo_runtime_status"] = "OK"
        report["recommendations"].append(
            "DEMO_MODE is enabled: seeded demo data can drive the dashboard without live market coverage."
        )

    report["redis"]["memory"] = await redis_client.info("memory")
    report["redis"]["keyspace"] = await redis_client.info("keyspace")
    return report


async def status_broadcaster():
    """Broadcast system status every 5 seconds."""
    while True:
        try:
            heartbeats = await monitor.get_all_heartbeats()
            metrics = await monitor.get_all_metrics()
            uptime = monitor.get_uptime()
            prices = await get_current_prices()

            # Check Redis connectivity
            redis_status = "alive"
            try:
                await monitor.redis.ping()
            except Exception:
                redis_status = "dead"

            status = {
                "type": "system_status",
                "heartbeats": heartbeats,
                "metrics": metrics,
                "uptime": uptime,
                "redis_status": redis_status,
                "last_update": time.time(),
            }
            logger.debug(f"Sending system status with {len(prices)} prices")
            await broadcast(json.dumps(status))
        except Exception as e:
            logger.error(f"Status broadcast error: {e}")
        await asyncio.sleep(5)


@app.on_event("startup")
async def startup_event():
    """Start background tasks on app startup."""
    asyncio.create_task(pubsub_listener())
    asyncio.create_task(status_broadcaster())
    logger.info("Web server started with PubSub and status broadcasting")


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket endpoint for real-time updates."""
    await websocket.accept()
    connections.add(websocket)
    logger.info(f"WebSocket client connected. Total clients: {len(connections)}")
    try:
        while True:
            # Keep connection alive, receive any client messages if needed
            data = await websocket.receive_text()
            # Echo back or ignore
            await websocket.send_text(f"Echo: {data}")
    except Exception as e:
        logger.info(f"WebSocket client disconnected: {e}")
    finally:
        connections.remove(websocket)
        logger.info(f"WebSocket client removed. Total clients: {len(connections)}")


@app.get("/")
async def read_root():
    """Serve the index.html file."""
    return FileResponse("templates/index.html", headers={"Cache-Control": "no-store"})


@app.get("/simple")
async def simple_dashboard():
    """Serve the simplified decision-oriented dashboard."""
    return FileResponse("templates/simple.html", headers={"Cache-Control": "no-store"})


@app.get("/landing")
async def landing_page():
    """Serve the public landing page."""
    return FileResponse("templates/landing.html", headers={"Cache-Control": "no-store"})


@app.get("/demo.gif")
async def landing_demo_gif():
    """Serve the landing page demo animation."""
    return FileResponse(
        "templates/demo.gif",
        media_type="image/gif",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/assets/demo.gif")
async def landing_demo_asset():
    """Serve the landing page demo animation from an asset URL."""
    return FileResponse(
        "templates/demo.gif",
        media_type="image/gif",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/visual-check")
async def visual_check_page():
    """Serve the manual TradingView screenshot analyzer page."""
    return FileResponse("templates/visual_check.html")


@app.get("/relative-strength")
async def relative_strength_page():
    """Serve the alt leaders vs BTC dashboard page."""
    return FileResponse(
        "templates/relative_strength.html", headers={"Cache-Control": "no-store"}
    )


@app.get("/alts-vs-btc")
async def alts_vs_btc_page():
    """Serve the alt leaders vs BTC dashboard page."""
    return FileResponse(
        "templates/relative_strength.html", headers={"Cache-Control": "no-store"}
    )


@app.get("/api/health-report")
async def health_report_api():
    """Return machine-readable runtime health report."""
    return await build_health_report()


def alert_timestamp(alert: dict) -> float:
    try:
        return float(alert.get("timestamp") or 0)
    except (TypeError, ValueError):
        return 0.0


async def recent_stream_alerts(count: int = 1000) -> list[dict]:
    alerts = []
    entries = await redis_client.xrevrange("signal_analytics", count=count)
    for _, fields in entries:
        raw = fields.get("data")
        if not raw:
            continue
        try:
            alerts.append(json.loads(raw))
        except json.JSONDecodeError:
            continue
    return alerts


def pick_by_symbol(items: list[dict], symbol: str | None) -> dict | None:
    if symbol:
        for item in items:
            if item.get("symbol") == symbol:
                return item
    return items[0] if items else None


def exact_by_symbol(items: list[dict], symbol: str | None) -> dict | None:
    if not symbol:
        return None
    for item in items:
        if item.get("symbol") == symbol:
            return item
    return None


def build_presentation_reasoning(primary: dict | None, liq: dict | None) -> list[str]:
    if not primary:
        return ["Waiting for a high-priority market event."]

    reasons = []
    direction = str(primary.get("direction") or "").upper()
    change_pct = primary.get("change_pct")
    volume_ratio = primary.get("volume_ratio_60m")
    window = primary.get("window_minutes")

    if change_pct is not None:
        reasons.append(f"Price moved {change_pct}% {direction.lower()} from reference.")
    if volume_ratio is not None:
        reasons.append(f"Volume is {volume_ratio}x above the recent baseline.")
    if window is not None:
        reasons.append(f"Move happened inside the {window}m event window.")
    if liq:
        reasons.append("Liquidation pressure is available as market context.")
    if not reasons:
        reasons.extend(primary.get("reasoning") or [])
    return reasons[:4]


@app.get("/api/presentation-state")
async def presentation_state_api():
    """Return one assembled first-screen state for the presentation dashboard."""
    try:
        stream_alerts = await recent_stream_alerts(1000)
        super_alerts = [
            alert for alert in stream_alerts if alert.get("type") == "super_alert"
        ]
        liquidation_alerts = [
            alert for alert in stream_alerts if alert.get("type") == "liquidation_alert"
        ]
        normal_alerts = [alert for alert in stream_alerts if not alert.get("type")]

        if DEMO_MODE:
            demo_symbols = {"XRPUSDT", "SUIUSDT", "SOLUSDT", "DOGEUSDT", "PEPEUSDT"}
            demo_super_alerts = [
                alert for alert in super_alerts if alert.get("symbol") in demo_symbols
            ]
            demo_liquidation_alerts = [
                alert
                for alert in liquidation_alerts
                if alert.get("symbol") in demo_symbols
            ]
            primary = max(
                demo_super_alerts or super_alerts, key=alert_timestamp, default=None
            )
            liquidation_contexts = demo_liquidation_alerts or liquidation_alerts
        else:
            primary = max(super_alerts, key=alert_timestamp, default=None)
            liquidation_contexts = liquidation_alerts

        if not primary and normal_alerts:
            primary = max(
                normal_alerts, key=lambda alert: float(alert.get("score") or 0)
            )

        symbol = primary.get("symbol") if primary else None
        if symbol and not primary.get("price"):
            realtime = await redis_client.hgetall(f"realtime:{symbol}")
            price = realtime.get("last_price")
            if price:
                primary["price"] = float(price)

        liquidation_context = pick_by_symbol(liquidation_contexts, symbol)

        stat_events = [dict(event) for event in event_store.get_recent_events(50)]
        statistical_event = exact_by_symbol(stat_events, symbol)
        if not statistical_event and DEMO_MODE:
            statistical_event = stat_events[0] if stat_events else None
        if statistical_event:
            statistical_event["stats"] = event_store.get_matching_stats(
                statistical_event
            )

        liq_ai_events = []
        for event in event_store.get_recent_liquidation_events(50):
            item = dict(event)
            stats = (
                event_store.get_liquidation_similarity_stats(
                    item, LIQUIDATION_DECISION_WINDOW_MINUTES
                )
                or event_store.get_matching_liquidation_stats(item)
                or {}
            )
            decision = decide_liquidation_signal(item, stats)
            item["stats"] = stats
            item["decision"] = decision
            item["signal"] = decision.get("signal")
            item["confidence"] = decision.get("confidence")
            item["continuation_probability"] = stats.get("continuation_probability")
            item["mean_reversion_probability"] = stats.get("mean_reversion_probability")
            item["sample_size"] = stats.get("sample_size")
            liq_ai_events.append(item)

        liquidation_ai = exact_by_symbol(liq_ai_events, symbol)
        if not liquidation_ai:
            liquidation_ai = (
                next(
                    (
                        event
                        for event in liq_ai_events
                        if event.get("signal") in {"LONG", "SHORT"}
                    ),
                    liq_ai_events[0] if liq_ai_events else None,
                )
                if DEMO_MODE
                else None
            )

        decision = (liquidation_ai or {}).get("decision") or {}
        signal = (
            decision.get("signal") or (liquidation_ai or {}).get("signal") or "WATCH"
        )
        confidence = (
            decision.get("confidence")
            or (liquidation_ai or {}).get("confidence")
            or "LOW"
        )

        return {
            "demo_mode": DEMO_MODE,
            "generated_at": time.time() * 1000,
            "primary_alert": primary,
            "why_it_matters": build_presentation_reasoning(
                primary, liquidation_context
            ),
            "liquidation_context": liquidation_context,
            "statistical_event": statistical_event,
            "liquidation_ai": liquidation_ai,
            "decision": {
                "signal": signal,
                "confidence": confidence,
                "mode": decision.get("mode") or (liquidation_ai or {}).get("mode"),
                "expected_window": decision.get("expected_window") or "60m",
            },
        }
    except Exception as e:
        logger.error(f"Presentation state API error: {e}")
        return JSONResponse({"error": str(e)}, status_code=500)


@app.get("/api/recent-alerts")
async def recent_alerts_api(limit: int = 100, min_score: float = 0):
    """Return recent scanner alerts stored in Redis Stream."""
    limit = max(1, min(limit, 200))
    alerts = []
    try:
        scan_count = 5000 if min_score > 0 else limit * 3
        entries = await redis_client.xrevrange("signal_analytics", count=scan_count)
        for _, fields in entries:
            raw = fields.get("data")
            if not raw:
                continue
            try:
                alert = json.loads(raw)
            except json.JSONDecodeError:
                continue

            score = float(alert.get("score") or 0)
            if score < min_score:
                continue

            symbol = alert.get("symbol")
            if symbol and not alert.get("price"):
                realtime = await redis_client.hgetall(f"realtime:{symbol}")
                price = realtime.get("last_price")
                if price:
                    alert["price"] = float(price)

            alerts.append(alert)
            if len(alerts) >= limit:
                break
    except Exception as e:
        logger.error(f"Recent alerts API error: {e}")
        return JSONResponse({"alerts": [], "error": str(e)}, status_code=500)

    return {"alerts": alerts}


@app.get("/api/recent-telegram-alerts")
async def recent_telegram_alerts_api(limit: int = 50, since: float = 0):
    """Return Telegram alerts mirrored to the dashboard."""
    limit = max(1, min(limit, 100))
    alerts = []
    try:
        entries = await redis_client.xrevrange("telegram_alerts", count=1000)
        for _, fields in entries:
            raw = fields.get("data")
            if not raw:
                continue
            try:
                alert = json.loads(raw)
            except json.JSONDecodeError:
                continue

            timestamp = float(alert.get("timestamp") or 0)
            if since and timestamp < since:
                continue

            alerts.append(alert)
            if len(alerts) >= limit:
                break
    except Exception as e:
        logger.error(f"Recent Telegram alerts API error: {e}")
        return JSONResponse({"alerts": [], "error": str(e)}, status_code=500)

    return {"alerts": alerts}


@app.get("/api/relative-strength")
async def relative_strength_api(
    window: str = "15m",
    min_alt_change: float = 5.0,
    min_excess: float = 3.0,
    limit: int = 50,
):
    """Return altcoin leaders ranked by excess return versus BTC."""
    try:
        contexts = await fetch_relative_strength_contexts(SYMBOLS)
        return build_relative_strength(
            contexts,
            symbols=SYMBOLS,
            window=window,
            min_alt_change=min_alt_change,
            min_excess=min_excess,
            limit=limit,
            now_ms=time.time() * 1000,
        )
    except Exception as e:
        logger.error(f"Relative strength API error: {e}")
        return JSONResponse({"leaders": [], "error": str(e)}, status_code=500)


@app.get("/api/events/recent")
async def recent_statistical_events_api(limit: int = 100):
    """Return recent statistical impulse events from SQLite."""
    limit = max(1, min(limit, 500))
    try:
        events = event_store.get_recent_events(limit)
        enriched = []
        for event in events:
            item = dict(event)
            item["stats"] = event_store.get_matching_stats(event)
            enriched.append(item)
        return {"events": enriched}
    except Exception as e:
        logger.error(f"Recent statistical events API error: {e}")
        return JSONResponse({"events": [], "error": str(e)}, status_code=500)


@app.get("/api/stats")
async def event_stats_api(limit: int = 500):
    """Return cached statistical edge groups."""
    limit = max(1, min(limit, 1000))
    try:
        return {"stats": event_store.get_stats(limit)}
    except Exception as e:
        logger.error(f"Statistical event stats API error: {e}")
        return JSONResponse({"stats": [], "error": str(e)}, status_code=500)


@app.get("/api/btc-impulse-events/recent")
async def recent_btc_impulse_events_api(limit: int = 50):
    """Return BTC impulse alt-rotation events from SQLite."""
    limit = max(1, min(limit, 200))
    try:
        return {"events": event_store.get_recent_btc_impulse_events(limit)}
    except Exception as e:
        logger.error(f"BTC impulse events API error: {e}")
        return JSONResponse({"events": [], "error": str(e)}, status_code=500)


@app.get("/api/liquidation-events/recent")
async def recent_liquidation_events_api(limit: int = 100):
    """Return recent liquidation statistical events from SQLite."""
    limit = max(1, min(limit, 500))
    try:
        events = event_store.get_recent_liquidation_events(limit)
        enriched = []
        for event in events:
            item = dict(event)
            stats = (
                event_store.get_liquidation_similarity_stats(
                    event, LIQUIDATION_DECISION_WINDOW_MINUTES
                )
                or event_store.get_matching_liquidation_stats(event)
                or {}
            )
            decision = decide_liquidation_signal(event, stats)
            item["stats"] = stats
            item["decision"] = decision
            item["signal"] = decision.get("signal")
            item["mode"] = decision.get("mode")
            item["bias"] = decision.get("bias")
            item["confidence"] = decision.get("confidence")
            item["edge_score"] = decision.get("edge_score")
            item["continuation_probability"] = stats.get("continuation_probability")
            item["mean_reversion_probability"] = stats.get("mean_reversion_probability")
            item["sample_size"] = stats.get("sample_size")
            item["stats_mode"] = stats.get("stats_mode")
            item["median_return_60m"] = decision.get("median_return_60m")
            item["avg_max_adverse_60m"] = decision.get("avg_max_adverse_60m")
            item["avg_max_favorable_60m"] = decision.get("avg_max_favorable_60m")
            item["edge_ratio"] = decision.get("edge_ratio")
            item["expected_reward_risk"] = decision.get("expected_reward_risk")
            item["risk_notes"] = decision.get("risk_notes")
            item["exhaustion_score"] = decision.get("exhaustion_score")
            item["exhaustion_state"] = decision.get("exhaustion_state")
            item["relative_strength_value"] = decision.get("relative_strength_value")
            item["relative_strength_state"] = decision.get("relative_strength_state")
            enriched.append(item)
        return {"events": enriched}
    except Exception as e:
        logger.error(f"Recent liquidation events API error: {e}")
        return JSONResponse({"events": [], "error": str(e)}, status_code=500)


@app.get("/api/liquidation-decisions/recent")
async def recent_liquidation_decisions_api(limit: int = 100):
    """Return persisted liquidation decision history from SQLite."""
    limit = max(1, min(limit, 500))
    try:
        decisions = []
        for decision in event_store.get_recent_liquidation_decisions(limit):
            item = dict(decision)
            item["outcomes"] = event_store.get_liquidation_decision_outcomes(
                decision.get("id")
            )
            decisions.append(item)
        return {"decisions": decisions}
    except Exception as e:
        logger.error(f"Recent liquidation decisions API error: {e}")
        return JSONResponse({"decisions": [], "error": str(e)}, status_code=500)


@app.get("/api/liquidation-decision/{decision_id}/outcomes")
async def liquidation_decision_outcomes_api(decision_id: int):
    """Return outcome windows for one liquidation decision."""
    try:
        return {"outcomes": event_store.get_liquidation_decision_outcomes(decision_id)}
    except Exception as e:
        logger.error(f"Liquidation decision outcomes API error: {e}")
        return JSONResponse({"outcomes": [], "error": str(e)}, status_code=500)


@app.get("/api/liquidation-decision-stats")
async def liquidation_decision_stats_api(limit: int = 500, rebuild: bool = False):
    """Return aggregated performance stats for liquidation decisions."""
    limit = max(1, min(limit, 1000))
    try:
        rebuilt = event_store.rebuild_liquidation_decision_stats() if rebuild else 0
        return {
            "stats": event_store.get_liquidation_decision_stats(limit),
            "rebuilt": rebuilt,
        }
    except Exception as e:
        logger.error(f"Liquidation decision stats API error: {e}")
        return JSONResponse({"stats": [], "error": str(e)}, status_code=500)


@app.get("/api/liquidation-bursts/recent")
async def recent_liquidation_bursts_api(limit: int = 100):
    limit = max(1, min(limit, 500))
    try:
        bursts = event_store.get_recent_liquidation_bursts(limit)
        enriched = []
        for burst in bursts:
            item = dict(burst)
            outcomes = event_store.get_liquidation_burst_outcomes(burst.get("id"))
            item["outcomes"] = outcomes
            enriched.append(item)
        return {"bursts": enriched}
    except Exception as e:
        logger.error(f"Recent liquidation bursts API error: {e}")
        return JSONResponse({"bursts": [], "error": str(e)}, status_code=500)


@app.get("/api/liquidation-burst/{burst_id}")
async def liquidation_burst_detail_api(burst_id: int):
    try:
        burst = event_store.get_liquidation_burst_by_id(burst_id)
        if not burst:
            return JSONResponse({"error": "Burst not found"}, status_code=404)
        outcomes = event_store.get_liquidation_burst_outcomes(burst_id)
        stats = event_store.get_liquidation_burst_stats(limit=100)
        return {"burst": burst, "outcomes": outcomes, "stats": stats}
    except Exception as e:
        logger.error(f"Liquidation burst detail API error: {e}")
        return JSONResponse({"error": str(e)}, status_code=500)


@app.get("/api/liquidation-burst-stats")
async def liquidation_burst_stats_api(limit: int = 500):
    limit = max(1, min(limit, 1000))
    try:
        return {"stats": event_store.get_liquidation_burst_stats(limit)}
    except Exception as e:
        logger.error(f"Liquidation burst stats API error: {e}")
        return JSONResponse({"stats": [], "error": str(e)}, status_code=500)


@app.get("/api/liquidation-stats")
async def liquidation_event_stats_api(limit: int = 500):
    """Return cached liquidation continuation/mean-reversion groups."""
    limit = max(1, min(limit, 1000))
    try:
        return {"stats": event_store.get_liquidation_stats(limit)}
    except Exception as e:
        logger.error(f"Liquidation event stats API error: {e}")
        return JSONResponse({"stats": [], "error": str(e)}, status_code=500)


@app.get("/health-report")
async def health_report_page():
    """Serve a readable scanner health report page."""
    report = await build_health_report()
    status_class = {"OK": "ok", "WARN": "warn", "FAIL": "fail"}.get(
        report["overall_status"], "warn"
    )
    stale_preview = ", ".join(report["realtime"]["stale_symbols"][:20]) or "none"
    missing_preview = ", ".join(report["realtime"]["missing_symbols"][:20]) or "none"
    recommendations = report["recommendations"] or ["No immediate action required."]
    recommendations_html = "".join(
        f"<li>{html.escape(item)}</li>" for item in recommendations
    )
    checks_html = "".join(f"""
        <div class="card">
            <div class="label">{html.escape(name)}</div>
            <div class="value {html.escape(str(check.get("status", "")).lower())}">{html.escape(str(check.get("status", "N/A")))}</div>
            <pre>{html.escape(json.dumps(check, indent=2))}</pre>
        </div>
        """ for name, check in report["checks"].items())
    return HTMLResponse(f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Health Report</title>
    <style>
        :root {{
            --bg: #050505;
            --panel: rgba(0, 18, 20, 0.86);
            --accent: #00f3ff;
            --text: #e0e0e0;
            --muted: #7c8b91;
            --border: rgba(0, 243, 255, 0.22);
            --success: #00ff9d;
            --warning: #eab308;
            --error: #ff4d5e;
        }}
        * {{ box-sizing: border-box; }}
        body {{
            margin: 0;
            min-height: 100vh;
            background: linear-gradient(120deg, rgba(0, 243, 255, 0.08), rgba(0, 255, 157, 0.04)), var(--bg);
            color: var(--text);
            font-family: Consolas, "JetBrains Mono", monospace;
        }}
        main {{
            width: min(1180px, calc(100% - 28px));
            margin: 0 auto;
            padding: 24px 0 48px;
        }}
        a {{ color: var(--accent); text-decoration: none; }}
        .top, .panel, .card {{
            border: 1px solid var(--border);
            background: var(--panel);
            box-shadow: 0 0 28px rgba(0, 243, 255, 0.08);
        }}
        .top {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 16px;
            border-left: 2px solid var(--accent);
            padding: 16px;
            margin-bottom: 14px;
        }}
        h1 {{ margin: 0; text-transform: uppercase; }}
        .status {{ font-size: 28px; font-weight: 700; }}
        .ok {{ color: var(--success); }}
        .warn {{ color: var(--warning); }}
        .fail {{ color: var(--error); }}
        .grid {{
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 14px;
            margin-bottom: 14px;
        }}
        .panel, .card {{ padding: 14px; }}
        .label {{ color: var(--muted); font-size: 11px; text-transform: uppercase; }}
        .value {{ margin-top: 6px; color: #fff; font-size: 20px; font-weight: 700; }}
        pre {{
            white-space: pre-wrap;
            overflow: auto;
            color: var(--muted);
            font-size: 12px;
        }}
        ul {{ margin: 8px 0 0; padding-left: 18px; }}
        @media (max-width: 920px) {{ .grid {{ grid-template-columns: 1fr; }} .top {{ flex-direction: column; align-items: flex-start; }} }}
    </style>
</head>
<body>
    <main>
        <div class="top">
            <div>
                <h1>Health Report</h1>
                <div class="label">Generated: {time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(report["generated_at"]))}</div>
            </div>
            <div class="status {status_class}">{html.escape(report["overall_status"])}</div>
        </div>
        <section class="grid">
            <div class="panel"><div class="label">Symbols</div><div class="value">{report["symbols"]["configured"]}</div></div>
            <div class="panel"><div class="label">Fresh Realtime</div><div class="value">{report["realtime"]["fresh_symbols"]}</div></div>
            <div class="panel"><div class="label">Data Quality</div><div class="value">{report["data_quality"]["usable_symbols"]}</div></div>
            <div class="panel"><div class="label">Msgs/sec</div><div class="value">{html.escape(str(report["metrics"].get("msgs_per_sec", "0")))}</div></div>
            <div class="panel"><div class="label">Loop Latency</div><div class="value">{html.escape(str(report["metrics"].get("loop_latency_ms", "0")))} ms</div></div>
        </section>
        <section class="grid">
            {checks_html}
        </section>
        <section class="panel">
            <div class="label">Recommendations</div>
            <ul>{recommendations_html}</ul>
        </section>
        <section class="grid" style="margin-top: 14px;">
            <div class="panel"><div class="label">Missing Symbols</div><pre>{html.escape(missing_preview)}</pre></div>
            <div class="panel"><div class="label">Stale Symbols</div><pre>{html.escape(stale_preview)}</pre></div>
            <div class="panel"><div class="label">Redis Memory</div><pre>{html.escape(str(report["redis"].get("memory", {}).get("used_memory_human", "N/A")))}</pre></div>
            <div class="panel"><div class="label">Clients</div><pre>{report["websocket_clients"]}</pre></div>
        </section>
        <section class="panel" style="margin-top: 14px;">
            <div class="label">Raw JSON</div>
            <pre>{html.escape(json.dumps(report, indent=2))}</pre>
        </section>
    </main>
</body>
</html>""")


@app.get("/trader-description")
async def trader_description_page():
    """Serve a readable trader description page from trader.txt."""
    return await trader_description_language_page("en")


@app.get("/trader-description/{language}")
async def trader_description_language_page(language: str):
    """Serve a readable trader description page in the requested language."""
    language = language.lower()
    if language not in TRADER_DESCRIPTION_LANGUAGES:
        language = "en"

    language_label, source_file = TRADER_DESCRIPTION_LANGUAGES[language]
    try:
        text = source_file.read_text(encoding="utf-8")
    except FileNotFoundError:
        text = f"{source_file} not found"

    escaped_text = html.escape(text)
    try:
        observed_symbols = [
            line.strip()
            for line in SYMBOLS_DESCRIPTION_FILE.read_text(
                encoding="utf-8"
            ).splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
    except FileNotFoundError:
        observed_symbols = SYMBOLS

    symbols_count = len(observed_symbols)
    symbols_html = "".join(
        f'<span class="symbol-chip">{html.escape(symbol)}</span>'
        for symbol in observed_symbols
    )
    language_links = "".join(
        f'<a class="neo-btn {"active" if code == language else ""}" href="/trader-description{"" if code == "en" else f"/{code}"}">{html.escape(label)}</a>'
        for code, (label, _) in TRADER_DESCRIPTION_LANGUAGES.items()
    )
    return HTMLResponse(f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Scanner Description</title>
    <style>
        :root {{
            --bg: #050505;
            --panel: rgba(0, 18, 20, 0.86);
            --panel-strong: rgba(0, 12, 14, 0.96);
            --accent: #00f3ff;
            --text: #e0e0e0;
            --muted: #7c8b91;
            --border: rgba(0, 243, 255, 0.22);
            --success: #00ff9d;
        }}
        * {{
            box-sizing: border-box;
        }}
        body {{
            margin: 0;
            min-height: 100vh;
            background:
                linear-gradient(120deg, rgba(0, 243, 255, 0.08), rgba(0, 255, 157, 0.045), rgba(234, 179, 8, 0.035), rgba(0, 243, 255, 0.06)),
                radial-gradient(circle at 20% 10%, rgba(0, 243, 255, 0.08), transparent 28rem),
                radial-gradient(circle at 80% 0%, rgba(0, 255, 157, 0.05), transparent 22rem),
                var(--bg);
            background-size: 260% 260%, auto, auto, auto;
            color: var(--text);
            font-family: Consolas, "JetBrains Mono", monospace;
            animation: soft-gradient-shift 28s ease-in-out infinite;
        }}
        body::before {{
            content: "";
            position: fixed;
            inset: 0;
            background:
                linear-gradient(rgba(18, 16, 16, 0) 50%, rgba(0, 0, 0, 0.14) 50%),
                linear-gradient(90deg, rgba(255, 0, 0, 0.03), rgba(0, 255, 0, 0.012), rgba(0, 0, 255, 0.03));
            background-size: 100% 2px, 3px 100%;
            pointer-events: none;
            z-index: 50;
        }}
        @keyframes soft-gradient-shift {{
            0%, 100% {{ background-position: 0% 50%, center, center, center; }}
            50% {{ background-position: 100% 50%, center, center, center; }}
        }}
        main {{
            width: min(1120px, calc(100% - 28px));
            margin: 0 auto;
            padding: 24px 0 48px;
        }}
        a {{
            color: var(--accent);
            text-decoration: none;
        }}
        .top {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 16px;
            margin-bottom: 16px;
            border: 1px solid var(--border);
            border-left: 2px solid var(--accent);
            background: var(--panel);
            padding: 16px;
            box-shadow: 0 0 28px rgba(0, 243, 255, 0.08);
        }}
        .panel {{
            border: 1px solid var(--border);
            background: var(--panel);
            box-shadow: 0 0 28px rgba(0, 243, 255, 0.08);
        }}
        h1 {{
            margin: 0;
            color: #fff;
            font-size: clamp(24px, 4vw, 42px);
            line-height: 1;
            text-transform: uppercase;
            letter-spacing: 0;
        }}
        .sub {{
            margin: 7px 0 0;
            color: var(--muted);
            font-size: 12px;
            text-transform: uppercase;
        }}
        .neo-btn {{
            display: inline-flex;
            align-items: center;
            justify-content: center;
            min-height: 40px;
            border: 1px solid var(--accent);
            background: rgba(0, 243, 255, 0.08);
            padding: 0 14px;
            color: var(--accent);
            font-size: 11px;
            font-weight: 700;
            text-transform: uppercase;
            box-shadow: inset 0 0 10px rgba(0, 243, 255, 0.08);
        }}
        .neo-btn.active {{
            border-color: var(--success);
            color: var(--success);
            background: rgba(0, 255, 157, 0.12);
        }}
        .language-bar {{
            display: flex;
            flex-wrap: wrap;
            gap: 10px;
            margin-bottom: 14px;
            border: 1px solid var(--border);
            background: var(--panel);
            padding: 12px;
            box-shadow: 0 0 28px rgba(0, 243, 255, 0.08);
        }}
        .symbols-panel {{
            margin-top: 14px;
            border: 1px solid var(--border);
            border-left: 2px solid var(--accent);
            background: var(--panel);
            padding: 16px;
            box-shadow: 0 0 28px rgba(0, 243, 255, 0.08);
        }}
        .symbols-head {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 16px;
            margin-bottom: 12px;
            color: #fff;
            text-transform: uppercase;
        }}
        .symbols-count {{
            color: var(--success);
            font-size: 12px;
        }}
        .symbols-grid {{
            display: flex;
            flex-wrap: wrap;
            gap: 8px;
        }}
        .symbol-chip {{
            border: 1px solid var(--border);
            background: rgba(0, 0, 0, 0.28);
            padding: 6px 8px;
            color: var(--accent);
            font-size: 12px;
        }}
        pre {{
            white-space: pre-wrap;
            line-height: 1.6;
            border: 1px solid var(--border);
            border-left: 2px solid var(--success);
            background: var(--panel);
            padding: 18px 20px;
            overflow: auto;
            box-shadow: 0 0 28px rgba(0, 243, 255, 0.08);
            font-size: 14px;
        }}
        @media (max-width: 720px) {{
            .top {{
                align-items: flex-start;
                flex-direction: column;
            }}
        }}
    </style>
</head>
<body>
    <main>
        <div class="top">
            <div>
                <h1>Scanner Description</h1>
                <p class="sub">BYBIT_SPOT_SCANNER_V1 // trader guide // {html.escape(language_label)}</p>
            </div>
            <a class="neo-btn" href="/">Dashboard</a>
        </div>
        <nav class="language-bar" aria-label="Language translations">
            {language_links}
        </nav>
        <pre>{escaped_text}</pre>
        <section class="symbols-panel">
            <div class="symbols-head">
                <span>Observed Symbols</span>
                <span class="symbols-count">{symbols_count} active</span>
            </div>
            <div class="symbols-grid">
                {symbols_html}
            </div>
        </section>
    </main>
</body>
</html>""")


@app.post("/api/visual-check/analyze")
async def visual_check_analyze(request: Request):
    """Save 5m/15m/1h screenshots and send them to GPT visual analysis."""
    try:
        payload = await request.json()
        symbol = safe_symbol(payload.get("symbol", ""))
        images = payload.get("images", {})
        if not symbol:
            return JSONResponse({"error": "Symbol is required"}, status_code=400)

        missing = [
            timeframe for timeframe in VISUAL_TIMEFRAMES if not images.get(timeframe)
        ]
        if missing:
            return JSONResponse(
                {"error": f"Missing screenshots: {', '.join(missing)}"}, status_code=400
            )

        symbol_dir = SCREENSHOT_ROOT / symbol
        symbol_dir.mkdir(parents=True, exist_ok=True)

        stored = {}
        for timeframe in VISUAL_TIMEFRAMES:
            png_bytes = decode_png_data_url(images[timeframe])
            file_path = symbol_dir / f"{timeframe}.png"
            file_path.write_bytes(png_bytes)
            stored[timeframe] = str(file_path)

        logger.info(
            f"Visual analysis requested for {symbol}: saved {len(stored)} screenshots"
        )
        result = await analyze_chart_screenshots(symbol, images)
        await redis_client.hset(
            f"visual:analysis:{symbol}",
            mapping={
                "symbol": symbol,
                "model": result["model"],
                "analysis": result["analysis"],
                "raw_id": result.get("raw_id") or "",
                "updated_at": str(time.time()),
            },
        )

        return {"symbol": symbol, "stored": stored, **result}
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    except Exception as e:
        logger.exception(f"Visual analysis failed: {e}")
        return JSONResponse({"error": str(e)}, status_code=500)


@app.get("/health")
async def health_check():
    """Simple health check endpoint."""
    return {"status": "ok", "clients": len(connections), "demo_mode": DEMO_MODE}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=WEB_PORT)
