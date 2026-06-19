import asyncio
import signal
import uvicorn
import time
from uvicorn import Server
import threading
import json
from html import escape
import aiohttp
import redis.asyncio as redis
from analytics import AnalyticsEngine
from config import (
    STAT_EVENT_ENABLED,
    SYMBOLS,
    WASH_TRADING_RATIO,
    TELEGRAM_BOT_TOKEN,
    TELEGRAM_CHAT_ID,
    REDIS_HOST,
    REDIS_PORT,
    REDIS_DB,
    REDIS_PASSWORD,
    SCORING_WEIGHTS,
    SUPER_ALERT_ENABLED,
    SUPER_ALERT_CHANGE_PCT,
    SUPER_ALERT_WINDOW_MINUTES,
    SUPER_ALERT_COOLDOWN_MINUTES,
    SUPER_ALERT_VOLUME_RATIO_MIN,
    SUPER_ALERT_WARMUP_CYCLES,
    TELEGRAM_SEND_MAX_ATTEMPTS,
    TELEGRAM_SEND_BACKOFF_SECONDS,
    TELEGRAM_ALERTS_ENABLED,
    BTC_IMPULSE_ENABLED,
    LIQUIDATION_ALERT_ENABLED,
    LIQUIDATION_WINDOW_MINUTES,
    LIQUIDATION_IMBALANCE_RATIO,
    LIQUIDATION_MIN_TOTAL_USD,
    LIQUIDATION_MIN_PRICE_CHANGE_PCT,
    LIQUIDATION_COOLDOWN_MINUTES,
    LIQUIDATION_EVENT_ENABLED,
    LIQUIDATION_AI_TELEGRAM_ENABLED,
    LIQUIDATION_AI_MIN_CONFIDENCE,
    LIQUIDATION_AI_MIN_SAMPLE_SIZE,
    LIQUIDATION_DECISION_WINDOW_MINUTES,
    WEB_PORT,
    main_logger,
)
from btc_impulse_strategy import BtcImpulseDetector, BtcImpulseOutcomeTracker
from data_stream import BybitDataStream
from event_store import EventStore
from history_loader import HistoryLoader
from intelligence import SignalIntelligenceEngine
from liquidation_alerts import check_liquidation_alert
from liquidation_decision import decide_liquidation_signal
from liquidation_events import (
    LiquidationEventDetector,
    LiquidationOutcomeTracker,
    LiquidationStatsEngine,
    LiquidationDecisionOutcomeTracker,
    LiquidationBurstOutcomeTracker,
    LiquidationBurstStatsEngine,
)
from market_context import CoinMarketCapContext
from monitor import SystemMonitor
from storage import RedisStorage
from statistical_events import EventDetector, OutcomeTracker, StatsEngine
from super_alerts import check_super_alert

math_logger = main_logger
logger = main_logger


class CryptoScanner:
    def __init__(self):
        self.storage = RedisStorage()
        self.redis_pub = redis.Redis(
            host=REDIS_HOST,
            port=REDIS_PORT,
            db=REDIS_DB,
            password=REDIS_PASSWORD,
            decode_responses=True,
        )
        self.streamer = BybitDataStream()
        self.analytics = AnalyticsEngine()
        self.intelligence = SignalIntelligenceEngine()
        self.monitor = SystemMonitor()
        self.event_store = EventStore()
        self.event_detector = EventDetector(self.event_store)
        self.outcome_tracker = OutcomeTracker(self.event_store)
        self.stats_engine = StatsEngine(self.event_store)
        self.btc_impulse_detector = BtcImpulseDetector(self.event_store)
        self.btc_impulse_outcome_tracker = BtcImpulseOutcomeTracker(self.event_store)
        self.liquidation_event_detector = LiquidationEventDetector(self.event_store)
        self.liquidation_outcome_tracker = LiquidationOutcomeTracker(self.event_store)
        self.liquidation_stats_engine = LiquidationStatsEngine(self.event_store)
        self.liquidation_decision_outcome_tracker = LiquidationDecisionOutcomeTracker(
            self.event_store
        )
        self.liquidation_burst_outcome_tracker = LiquidationBurstOutcomeTracker(
            self.event_store
        )
        self.liquidation_burst_stats_engine = LiquidationBurstStatsEngine(
            self.event_store
        )
        self.market_context = CoinMarketCapContext(self.redis_pub)
        self.running = True
        self.telegram_queue = asyncio.Queue(maxsize=1000)
        self.confirmation_queue = asyncio.Queue(maxsize=1000)
        self.stats_rebuild_counter = 0
        self.scan_cycle_count = 0

    async def load_history(self):
        """Load historical data on startup."""
        loader = HistoryLoader()
        await loader.load_all_histories()

    async def send_telegram_alert(self, message: str) -> bool:
        """Send alert to Telegram."""
        if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
            logger.warning("Telegram not configured, skipping alert")
            return False
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        payload = {
            "chat_id": TELEGRAM_CHAT_ID,
            "text": message,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        async with aiohttp.ClientSession() as session:
            for attempt in range(1, max(1, TELEGRAM_SEND_MAX_ATTEMPTS) + 1):
                try:
                    async with session.post(url, json=payload) as resp:
                        if resp.status == 200:
                            return True

                        retry_after = None
                        body = {}
                        try:
                            body = await resp.json()
                            retry_after = (
                                body.get("parameters", {}).get("retry_after")
                                if isinstance(body, dict)
                                else None
                            )
                        except Exception:
                            pass

                        if attempt >= TELEGRAM_SEND_MAX_ATTEMPTS:
                            logger.error(
                                f"Telegram send failed: status={resp.status} body={body}"
                            )
                            return False

                        delay = (
                            float(retry_after)
                            if resp.status == 429 and retry_after
                            else TELEGRAM_SEND_BACKOFF_SECONDS * attempt
                        )
                        logger.warning(
                            f"Telegram send failed: status={resp.status}, retrying in {delay}s"
                        )
                        await asyncio.sleep(delay)
                except Exception as e:
                    if attempt >= TELEGRAM_SEND_MAX_ATTEMPTS:
                        logger.error(f"Telegram error after retries: {e}")
                        return False
                    delay = TELEGRAM_SEND_BACKOFF_SECONDS * attempt
                    logger.warning(f"Telegram error: {e}, retrying in {delay}s")
                    await asyncio.sleep(delay)
        return False

    async def telegram_worker(self):
        """Send Telegram alerts outside the scan loop."""
        while True:
            item = await self.telegram_queue.get()
            try:
                sent = await self.send_telegram_alert(item["message"])
                if sent:
                    web_alert = dict(item["alert"])
                    web_alert["source_type"] = web_alert.get("type")
                    web_alert["type"] = "telegram_alert"
                    web_alert_json = json.dumps(web_alert)
                    await self.redis_pub.xadd(
                        "telegram_alerts",
                        {"data": web_alert_json},
                        maxlen=1000,
                        approximate=True,
                    )
                    await self.redis_pub.publish("telegram_alerts", web_alert_json)
            finally:
                self.telegram_queue.task_done()

    def enqueue_telegram_alert(self, alert: dict):
        if alert.get("type") == "super_alert":
            self.enqueue_telegram_super_alert(alert)
            return

        intelligence = alert.get("intelligence", {})
        symbol = str(alert.get("symbol", "UNKNOWN"))
        score = alert.get("score", 0)
        price = alert.get("price", 0)
        tier = intelligence.get("tier", "N/A")
        status = intelligence.get("signal_status", "N/A")
        risk = intelligence.get("risk_level", "N/A")
        trap_probability = intelligence.get("trap_probability")
        explanation = intelligence.get("explanation")
        reasons = alert.get("reasoning") or ["No reasoning tags"]
        if isinstance(reasons, (list, tuple, set)):
            reasons_text = ", ".join(str(reason) for reason in reasons)
        else:
            reasons_text = str(reasons)
        tradingview_url = f"https://www.tradingview.com/chart/?symbol=BYBIT:{symbol}"
        tradingview_link = escape(tradingview_url, quote=True)

        trap_line = ""
        if trap_probability is not None:
            trap_line = f"\nTrap: <b>{escape(str(trap_probability))}</b>"

        explanation_line = ""
        if explanation:
            explanation_line = f"\n\n{escape(str(explanation))}"

        message = (
            f"<b>HIGH ALERT</b>\n"
            f"<b>{escape(symbol)}</b> | Score: <b>{escape(str(score))}</b>\n"
            f"Price: <code>{escape(str(price))}</code>\n\n"
            f"Tier: <b>{escape(str(tier))}</b>\n"
            f"Status: <b>{escape(str(status))}</b>\n"
            f"Risk: <b>{escape(str(risk))}</b>"
            f"{trap_line}\n\n"
            f"Signals: {escape(reasons_text)}"
            f"{explanation_line}\n\n"
            f'<a href="{tradingview_link}">Open TradingView chart</a>'
        )
        try:
            self.telegram_queue.put_nowait({"message": message, "alert": alert})
            logger.info(f"Queued Telegram alert for {symbol} score={score}")
        except asyncio.QueueFull:
            logger.error(
                f"Telegram queue full, dropped alert for {symbol} score={score}"
            )

    def enqueue_telegram_super_alert(self, alert: dict):
        symbol = str(alert.get("symbol", "UNKNOWN"))
        direction = str(alert.get("direction", "")).upper()
        change_pct = alert.get("change_pct", 0)
        price = alert.get("price", 0)
        reference_price = alert.get("reference_price", 0)
        window_minutes = alert.get("window_minutes", 0)
        reasons = alert.get("reasoning") or ["Large price move"]
        reasons_text = ", ".join(str(reason) for reason in reasons)
        tradingview_url = f"https://www.tradingview.com/chart/?symbol=BYBIT:{symbol}"
        tradingview_link = escape(tradingview_url, quote=True)

        message = (
            f"<b>SUPER ALERT {escape(direction)}</b>\n"
            f"<b>{escape(symbol)}</b> | Move: <b>{escape(str(change_pct))}%</b>\n"
            f"Price: <code>{escape(str(price))}</code>\n"
            f"Reference: <code>{escape(str(reference_price))}</code>\n"
            f"Window: <b>{escape(str(window_minutes))}m</b>\n\n"
            f"Reason: {escape(reasons_text)}\n\n"
            f'<a href="{tradingview_link}">Open TradingView chart</a>'
        )
        try:
            self.telegram_queue.put_nowait({"message": message, "alert": alert})
            logger.info(
                f"Queued Telegram super alert for {symbol} direction={direction} change={change_pct}%"
            )
        except asyncio.QueueFull:
            logger.error(f"Telegram queue full, dropped super alert for {symbol}")

    def enqueue_liquidation_ai_alert(self, event: dict, stats: dict, decision: dict):
        symbol = str(event.get("symbol", "UNKNOWN"))
        direction = str(event.get("direction", "UNKNOWN"))
        total_liq = float(event.get("total_liq_usd_5m") or 0)
        continuation = stats.get("continuation_probability", 0)
        mean_reversion = stats.get("mean_reversion_probability", 0)
        sample_size = stats.get("sample_size", 0)
        signal = decision.get("signal", "WATCH")
        confidence = decision.get("confidence", "LOW")
        message = (
            f"<b>{escape(symbol)}</b>\n\n"
            f"{escape(direction)}\n"
            f"Liquidation: <b>${total_liq:,.0f}</b>\n\n"
            f"Continuation: <b>{escape(str(continuation))}%</b>\n"
            f"Mean Reversion: <b>{escape(str(mean_reversion))}%</b>\n\n"
            f"Signal: <b>{escape(signal)}</b>\n"
            f"Confidence: <b>{escape(confidence)}</b>\n"
            f"Sample Size: <b>{escape(str(sample_size))}</b>"
        )
        try:
            alert = {
                "type": "liquidation_ai",
                "symbol": symbol,
                "direction": direction,
                "timestamp": event.get("timestamp_ms"),
                "event": event,
                "stats": stats,
                "decision": decision,
            }
            self.telegram_queue.put_nowait({"message": message, "alert": alert})
            logger.info(f"Queued Telegram liquidation AI alert for {symbol}")
        except asyncio.QueueFull:
            logger.error(
                f"Telegram queue full, dropped liquidation AI alert for {symbol}"
            )

    async def store_signal_analytics(self, alert: dict):
        if alert.get("type") in {"super_alert", "liquidation_alert"}:
            payload = dict(alert)
        else:
            payload = {
                "symbol": alert.get("symbol"),
                "score": alert.get("score"),
                "price": alert.get("price"),
                "timestamp": alert.get("timestamp"),
                "reasoning": alert.get("reasoning", []),
                "intelligence": alert.get("intelligence", {}),
            }
        try:
            await self.redis_pub.xadd(
                "signal_analytics",
                {"data": json.dumps(payload)},
                maxlen=5000,
                approximate=True,
            )
        except Exception as e:
            logger.error(
                f"Failed to store signal analytics for {alert.get('symbol')}: {e}"
            )

    async def confirmation_worker(self):
        """Evaluate post-signal continuation without blocking raw alerts."""
        while True:
            alert = await self.confirmation_queue.get()
            try:
                asyncio.create_task(self.delayed_signal_confirmation(alert))
            finally:
                self.confirmation_queue.task_done()

    async def delayed_signal_confirmation(self, alert: dict):
        await asyncio.sleep(60)
        await self.evaluate_signal_confirmation(alert)

    def enqueue_confirmation(self, alert: dict):
        try:
            self.confirmation_queue.put_nowait(alert)
        except asyncio.QueueFull:
            logger.error(
                f"Confirmation queue full, dropped follow-up for {alert.get('symbol')}"
            )

    async def evaluate_signal_confirmation(self, alert: dict):
        symbol = alert.get("symbol")
        entry_price = alert.get("price") or 0
        try:
            context = await self.storage.get_context(symbol)
            current_price = context.get("realtime", {}).get("last_price", 0)
            move_pct = (
                ((current_price - entry_price) / entry_price) * 100
                if entry_price
                else 0
            )
            trap_probability = alert.get("intelligence", {}).get("trap_probability", 0)

            if trap_probability >= 0.6 and move_pct < 0:
                outcome = "TRAP"
            elif move_pct >= 0.35:
                outcome = "CONFIRMED"
            elif move_pct <= -0.35:
                outcome = "FAILED"
            else:
                outcome = "UNRESOLVED"

            payload = {
                "symbol": symbol,
                "entry_price": entry_price,
                "current_price": current_price,
                "move_pct": round(move_pct, 4),
                "outcome": outcome,
                "source_timestamp": alert.get("timestamp"),
                "evaluated_at": time.time() * 1000,
                "tier": alert.get("intelligence", {}).get("tier"),
                "risk_level": alert.get("intelligence", {}).get("risk_level"),
            }
            await self.redis_pub.xadd(
                "signal_confirmations",
                {"data": json.dumps(payload)},
                maxlen=5000,
                approximate=True,
            )
            logger.info(f"Signal confirmation {symbol}: {outcome} move={move_pct:.4f}%")
        except Exception as e:
            logger.error(f"Failed signal confirmation for {symbol}: {e}")

    async def scan_symbol(self, symbol: str, start_time: float) -> dict:
        """Scan a single symbol and return analysis."""
        context = await self.storage.get_context(symbol)
        if not context or not context["realtime"]:
            return None

        quality = context.get("quality") or {}
        if quality and not quality.get("is_usable", False):
            logger.debug(
                f"Skipped {symbol} due to data quality: {quality.get('skip_reasons', [])}"
            )
            return None

        realtime = context["realtime"]
        prices = context["prices"]
        volumes = context["volumes"]

        # Apply Wash Trading Filter
        volume = realtime.get("minute_vol", 0)
        bid_depth = realtime.get("bid_depth", 0)
        ask_depth = realtime.get("ask_depth", 0)
        if quality and not quality.get("has_depth", False):
            logger.debug(f"Skipped {symbol} due to missing orderbook depth")
            return None

        wash_filter_passed = not (
            bid_depth + ask_depth == 0
            or volume / (bid_depth + ask_depth) > WASH_TRADING_RATIO
        )
        if not wash_filter_passed:
            logger.debug(f"Skipped {symbol} due to wash trading filter")
            return None

        # Calculate Metrics
        z_score = self.analytics.calculate_z_score(volumes)
        squeeze = self.analytics.detect_squeeze(prices)
        absorption = "Unavailable"

        # For relative strength, need BTC data
        btc_context = await self.storage.get_context("BTCUSDT")
        btc_prices = btc_context["prices"] if btc_context else prices
        rel_strength = self.analytics.get_relative_strength(prices, btc_prices)

        # Scoring
        score_z = (abs(z_score) if z_score else 0) * 100  # Normalize to 0-100
        score_squeeze = 100 if squeeze else 0
        score_absorption = 100 if absorption == "Bullish" else 0
        score_rs = (
            max(0, min(100, (rel_strength + 1) * 50)) if rel_strength else 0
        )  # Normalize

        total_score = (
            SCORING_WEIGHTS["z_score"] * score_z
            + SCORING_WEIGHTS["squeeze"] * score_squeeze
            + SCORING_WEIGHTS["absorption"] * score_absorption
            + SCORING_WEIGHTS["relative_strength"] * score_rs
        )

        latency = (asyncio.get_event_loop().time() - start_time) * 1000  # ms

        # Logic tags
        tags = []
        if squeeze:
            tags.append("Squeeze")
        if absorption == "Bullish":
            tags.append("Absorption")
        if z_score and abs(z_score) >= 2:
            tags.append("Volume Spike")
        elif z_score and abs(z_score) >= 1:
            tags.append("Volume Anomaly")
        if rel_strength and rel_strength > 0.05:
            tags.append("Strong vs BTC")
        elif rel_strength and rel_strength > 0:
            tags.append("Relative Strength")
        if not tags and total_score > 0:
            tags.append("Score Components")

        timestamp = realtime.get("last_update")
        if not timestamp or timestamp < 1_000_000_000_000:
            timestamp = time.time() * 1000

        return {
            "symbol": symbol,
            "score": round(total_score, 2),
            "price": realtime.get("last_price", 0),
            "reasoning": tags,
            "timestamp": timestamp,
            "debug": {
                "latency": round(latency, 2),
                "raw_values": {
                    "z_score": round(z_score, 2) if z_score else None,
                    "squeeze": int(squeeze),
                    "absorption": absorption,
                    "relative_strength": (
                        round(rel_strength, 4) if rel_strength else None
                    ),
                },
                "filter_status": [
                    int(wash_filter_passed),
                    int(squeeze),
                    int(absorption == "Bullish"),
                    int(rel_strength > 0.05 if rel_strength else False),
                ],
            },
        }

    async def main_loop(self):
        """Main scanning loop every 60 seconds."""
        while self.running:
            loop_start = asyncio.get_event_loop().time()
            logger.info("Starting scan cycle")
            alerts = []
            contexts = {}
            liquidation_alerts_created = 0
            btc_context = await self.storage.get_context("BTCUSDT")
            for symbol in SYMBOLS:
                context = await self.storage.get_context(symbol)
                contexts[symbol] = context
                result = await self.scan_symbol(symbol, loop_start)
                if result and result["score"] > 0:
                    alerts.append(
                        self.intelligence.enrich(result, context, btc_context)
                    )

                if (
                    SUPER_ALERT_ENABLED
                    and self.scan_cycle_count >= SUPER_ALERT_WARMUP_CYCLES
                ):
                    try:
                        super_alert = await check_super_alert(
                            self.storage,
                            symbol,
                            SUPER_ALERT_CHANGE_PCT,
                            SUPER_ALERT_WINDOW_MINUTES,
                            SUPER_ALERT_COOLDOWN_MINUTES,
                            min_volume_ratio=SUPER_ALERT_VOLUME_RATIO_MIN,
                        )
                        if super_alert:
                            alerts.append(super_alert)
                    except Exception:
                        logger.exception(f"Super alert check failed for {symbol}")
                elif SUPER_ALERT_ENABLED:
                    logger.debug(
                        f"Skipped super alert warmup for {symbol}: cycle={self.scan_cycle_count}"
                    )

                if LIQUIDATION_ALERT_ENABLED:
                    try:
                        liquidation_alert = await check_liquidation_alert(
                            self.storage,
                            symbol,
                            LIQUIDATION_MIN_TOTAL_USD,
                            LIQUIDATION_IMBALANCE_RATIO,
                            LIQUIDATION_MIN_PRICE_CHANGE_PCT,
                            LIQUIDATION_WINDOW_MINUTES,
                            LIQUIDATION_COOLDOWN_MINUTES,
                        )
                        if liquidation_alert:
                            liquidation_alerts_created += 1
                            alerts.append(liquidation_alert)
                    except Exception:
                        logger.exception(f"Liquidation alert check failed for {symbol}")

            # Sort by score descending
            alerts.sort(key=lambda x: x["score"], reverse=True)

            # Publish all alerts
            for alert in alerts:
                alert_json = json.dumps(alert)
                await self.redis_pub.publish("scanner_alerts", alert_json)
                await self.store_signal_analytics(alert)
                if not alert.get("type"):
                    self.enqueue_confirmation(alert)

                # Telegram is reserved for super alerts only.
                if TELEGRAM_ALERTS_ENABLED and alert.get("type") == "super_alert":
                    self.enqueue_telegram_alert(alert)

            rolled_over = 0
            for symbol in SYMBOLS:
                try:
                    if await self.storage.rollover_minute(symbol):
                        rolled_over += 1
                except Exception:
                    logger.exception(f"Minute rollover failed for {symbol}")

            if STAT_EVENT_ENABLED:
                await self.process_statistical_events()
            if BTC_IMPULSE_ENABLED:
                await self.process_btc_impulse_events(contexts)
            if LIQUIDATION_EVENT_ENABLED:
                await self.process_liquidation_events()

            total_latency = (asyncio.get_event_loop().time() - loop_start) * 1000  # ms
            await self.monitor.heartbeat("Engine")
            await self.monitor.set_metric("loop_latency_ms", total_latency)
            await self.monitor.set_metric(
                "liquidation_alerts_created", liquidation_alerts_created
            )

            logger.info(
                f"Scan cycle complete, published {len(alerts)} alerts, rolled over {rolled_over} symbols, total latency: {total_latency:.2f}ms"
            )
            self.scan_cycle_count += 1
            await asyncio.sleep(60)

    async def process_statistical_events(self):
        created = 0
        completed = 0
        for symbol in SYMBOLS:
            try:
                context = await self.storage.get_context(symbol)
                event = self.event_detector.maybe_create_event(symbol, context)
                if event:
                    created += 1
                    await self.redis_pub.publish(
                        "statistical_events", json.dumps(event)
                    )
            except Exception:
                logger.exception(f"Statistical event detection failed for {symbol}")

        for event in self.event_store.get_pending_events():
            try:
                context = await self.storage.get_context(event["symbol"])
                if self.outcome_tracker.process_event(event, context):
                    completed += 1
            except Exception:
                logger.exception(f"Outcome tracking failed for event {event.get('id')}")

        self.stats_rebuild_counter += 1
        rebuilt = 0
        if self.stats_rebuild_counter >= 5 or completed:
            self.stats_rebuild_counter = 0
            rebuilt = self.stats_engine.rebuild()

        await self.monitor.set_metric("stat_events_created", created)
        await self.monitor.set_metric("stat_events_completed", completed)
        if rebuilt:
            await self.monitor.set_metric("stat_groups", rebuilt)
        logger.info(
            f"Statistical event cycle complete, created={created}, completed={completed}, stat_groups={rebuilt}"
        )

    async def process_btc_impulse_events(self, contexts: dict):
        created = 0
        completed = 0
        try:
            event = self.btc_impulse_detector.maybe_create_event(contexts, SYMBOLS)
            if event:
                created = 1
        except Exception:
            logger.exception("BTC impulse event detection failed")

        for event in self.event_store.get_pending_btc_impulse_events():
            try:
                if self.btc_impulse_outcome_tracker.process_event(event, contexts):
                    completed += 1
            except Exception:
                logger.exception(
                    f"BTC impulse outcome tracking failed for event {event.get('id')}"
                )

        await self.monitor.set_metric("btc_impulse_events_created", created)
        await self.monitor.set_metric("btc_impulse_events_completed", completed)
        logger.info(
            f"BTC impulse cycle complete, created={created}, completed={completed}"
        )

    async def process_liquidation_events(self):
        created = 0
        completed = 0
        try:
            btc_context = await self.storage.get_context("BTCUSDT")
        except Exception:
            logger.exception("Failed to load BTC context for liquidation decisions")
            btc_context = {}
        for symbol in SYMBOLS:
            try:
                context = await self.storage.get_context(symbol)
                liquidation_context = await self.storage.get_liquidation_context(
                    symbol, LIQUIDATION_WINDOW_MINUTES
                )
                total_liq_usd = float(liquidation_context.get("total_liq_usd") or 0)
                cmc_context = (
                    await self.market_context.get_context(symbol)
                    if total_liq_usd >= LIQUIDATION_MIN_TOTAL_USD
                    else {}
                )
                event = self.liquidation_event_detector.maybe_create_event(
                    symbol, context, liquidation_context, cmc_context, btc_context
                )
                if event:
                    created += 1
                    stats = (
                        self.event_store.get_liquidation_similarity_stats(
                            event, LIQUIDATION_DECISION_WINDOW_MINUTES
                        )
                        or {}
                    )
                    decision = decide_liquidation_signal(event, stats)
                    self.event_store.insert_liquidation_decision(event, decision)
                    if (
                        LIQUIDATION_AI_TELEGRAM_ENABLED
                        and decision.get("signal") in {"LONG", "SHORT"}
                        and decision.get("confidence") == LIQUIDATION_AI_MIN_CONFIDENCE
                        and int(stats.get("sample_size") or 0)
                        >= LIQUIDATION_AI_MIN_SAMPLE_SIZE
                    ):
                        self.enqueue_liquidation_ai_alert(event, stats, decision)
            except Exception:
                logger.exception(f"Liquidation event detection failed for {symbol}")

        for event in self.event_store.get_pending_liquidation_events():
            try:
                context = await self.storage.get_context(event["symbol"])
                if self.liquidation_outcome_tracker.process_event(event, context):
                    completed += 1
            except Exception:
                logger.exception(
                    f"Liquidation outcome tracking failed for event {event.get('id')}"
                )

        decision_completed = 0
        for decision in self.event_store.get_pending_liquidation_decisions():
            try:
                context = await self.storage.get_context(decision["symbol"])
                if self.liquidation_decision_outcome_tracker.process_decision_outcomes(
                    decision, context
                ):
                    decision_completed += 1
            except Exception:
                logger.exception(
                    f"Liquidation decision outcome tracking failed for decision {decision.get('id')}"
                )

        burst_completed = 0
        for burst in self.event_store.get_pending_liquidation_bursts():
            try:
                context = await self.storage.get_context(burst["symbol"])
                if self.liquidation_burst_outcome_tracker.process_burst_outcomes(
                    burst, context
                ):
                    burst_completed += 1
            except Exception:
                logger.exception(
                    f"Liquidation burst outcome tracking failed for burst {burst.get('id')}"
                )

        rebuilt = 0
        if self.stats_rebuild_counter == 0 or completed or burst_completed:
            self.liquidation_stats_engine.rebuild()
            rebuilt = self.liquidation_burst_stats_engine.rebuild()
        decision_stats = 0
        if decision_completed:
            decision_stats = self.event_store.rebuild_liquidation_decision_stats()

        await self.monitor.set_metric("liq_stat_events_created", created)
        await self.monitor.set_metric("liq_stat_events_completed", completed)
        await self.monitor.set_metric(
            "liq_decision_outcomes_completed", decision_completed
        )
        if decision_stats:
            await self.monitor.set_metric("liq_decision_stat_groups", decision_stats)
        if rebuilt:
            await self.monitor.set_metric("liq_stat_groups", rebuilt)
        logger.info(
            f"Liquidation event cycle complete, created={created}, completed={completed}, decision_completed={decision_completed}, decision_stat_groups={decision_stats}, stat_groups={rebuilt}"
        )

    async def run(self):
        """Run the full scanner system."""
        # Load history
        await self.load_history()

        # Start streamer
        streamer_task = asyncio.create_task(self.streamer.run())
        telegram_task = asyncio.create_task(self.telegram_worker())
        confirmation_task = asyncio.create_task(self.confirmation_worker())

        # Start web server in separate thread
        def run_web_server():
            server = Server(
                uvicorn.Config(
                    "web_server:app", host="0.0.0.0", port=WEB_PORT, log_level="info"
                )
            )
            asyncio.run(server.serve())

        web_thread = threading.Thread(target=run_web_server, daemon=True)
        web_thread.start()

        # Handle shutdown
        def shutdown_handler(signum, frame):
            logger.info("Shutdown signal received")
            self.running = False

        signal.signal(signal.SIGINT, shutdown_handler)
        signal.signal(signal.SIGTERM, shutdown_handler)

        try:
            await self.main_loop()
        except Exception as e:
            logger.error(f"Main loop error: {e}")
        finally:
            streamer_task.cancel()
            telegram_task.cancel()
            confirmation_task.cancel()
            await self.redis_pub.aclose()
            logger.info("Scanner shut down")


if __name__ == "__main__":
    scanner = CryptoScanner()
    asyncio.run(scanner.run())
