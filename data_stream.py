import asyncio
import aiohttp
import websockets
import json
import time
from typing import List, Dict, Any
from config import (
    LIQUIDATION_BURST_ENABLED,
    LIQUIDATION_BURST_STORE_RAW_PRINTS,
    LIQUIDATION_RETENTION_MINUTES,
    LIQUIDATION_STREAM_ENABLED,
    SYMBOLS,
    logger,
)
from event_store import EventStore
from liquidation_events import LiquidationBurstAggregator
from storage import RedisStorage
from monitor import SystemMonitor

BYBIT_LINEAR_INSTRUMENTS_URL = "https://api.bybit.com/v5/market/instruments-info"


class BybitDataStream:
    def __init__(self):
        self.uri = "wss://stream.bybit.com/v5/public/spot"
        self.liquidation_uri = "wss://stream.bybit.com/v5/public/linear"
        self.storage = RedisStorage()
        self.event_store = EventStore()
        self.liquidation_burst_aggregator = LiquidationBurstAggregator()
        self.monitor = SystemMonitor()
        self.symbols = SYMBOLS
        self.reconnect_delay = 1
        self.liquidation_reconnect_delay = 1
        self.max_reconnect_delay = 60
        self.message_count = 0
        self.liquidation_message_count = 0
        self.subscription_error_count = 0
        self.liquidation_subscription_error_count = 0
        self.liquidation_symbols = None

    async def subscribe_topics(self, websocket):
        """Subscribe per symbol so one invalid symbol does not reject unrelated topics."""
        self.subscription_error_count = 0
        await self.monitor.set_metric("subscription_errors", 0)
        subscribed_topics = 0
        for symbol in self.symbols:
            topics = [
                f"tickers.{symbol}",
                f"publicTrade.{symbol}",
                f"orderbook.50.{symbol}",
            ]
            subscribe_msg = {"op": "subscribe", "args": topics}
            await websocket.send(json.dumps(subscribe_msg))
            subscribed_topics += len(topics)
            logger.info(f"Subscribe requested for {symbol}: {len(topics)} topics")
            await asyncio.sleep(0.1)

        logger.info(
            f"Total subscribe requested for {subscribed_topics} topics across {len(self.symbols)} symbols"
        )

    async def subscribe_liquidation_topics(self, websocket):
        """Subscribe to liquidation topics on the linear public stream."""
        self.liquidation_subscription_error_count = 0
        await self.monitor.set_metric("liquidation_subscription_errors", 0)
        symbols = await self.get_liquidation_symbols()
        subscribed_topics = 0
        for symbol in symbols:
            topic = f"allLiquidation.{symbol}"
            await websocket.send(json.dumps({"op": "subscribe", "args": [topic]}))
            subscribed_topics += 1
            logger.info(f"Liquidation subscribe requested for {symbol}")
            await asyncio.sleep(0.05)

        logger.info(
            f"Total liquidation subscribe requested for {subscribed_topics} symbols"
        )

    async def get_liquidation_symbols(self) -> List[str]:
        if self.liquidation_symbols is not None:
            return self.liquidation_symbols

        linear_symbols = await self.fetch_linear_symbols()
        if linear_symbols:
            symbols = [symbol for symbol in self.symbols if symbol in linear_symbols]
            skipped = sorted(set(self.symbols) - set(symbols))
            if skipped:
                logger.info(
                    f"Skipping {len(skipped)} symbols without Bybit linear instrument: {', '.join(skipped)}"
                )
        else:
            symbols = [symbol for symbol in self.symbols if symbol.endswith("USDT")]
            logger.warning(
                "Could not validate Bybit linear instruments; falling back to USDT symbols"
            )

        self.liquidation_symbols = symbols
        return symbols

    async def fetch_linear_symbols(self) -> set[str]:
        symbols = set()
        cursor = None
        timeout = aiohttp.ClientTimeout(total=15)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                while True:
                    params = {"category": "linear", "limit": "1000"}
                    if cursor:
                        params["cursor"] = cursor
                    async with session.get(
                        BYBIT_LINEAR_INSTRUMENTS_URL, params=params
                    ) as response:
                        if response.status != 200:
                            logger.warning(
                                f"Bybit linear instruments request failed: HTTP {response.status}"
                            )
                            return set()
                        payload = await response.json()

                    if payload.get("retCode") != 0:
                        logger.warning(
                            f"Bybit linear instruments request failed: {payload}"
                        )
                        return set()

                    result = payload.get("result") or {}
                    for instrument in result.get("list") or []:
                        if instrument.get("status") == "Trading":
                            symbol = instrument.get("symbol")
                            if symbol:
                                symbols.add(str(symbol).upper())

                    cursor = result.get("nextPageCursor")
                    if not cursor:
                        return symbols
        except Exception as e:
            logger.warning(f"Failed to fetch Bybit linear instruments: {e}")
            return set()

    async def process_ticker(self, topic: str, data: Dict[str, Any]):
        """Обработать данные тикера: извлечь lastPrice и обновить в storage"""
        symbol = topic.split(".")[-1].upper()
        if "lastPrice" in data:
            last_price = float(data["lastPrice"])
            await self.storage.update_ticker(symbol, last_price)
            logger.debug(f"Processed ticker for {symbol}: {last_price}")

    async def process_public_trade(self, topic: str, data: List[Dict[str, Any]]):
        """Обработать публичные сделки: для каждой извлечь volume и side, обновить trades"""
        symbol = topic.split(".")[-1].upper()
        for trade in data:
            volume = float(trade["v"])
            side = trade["S"]
            await self.storage.update_trades(symbol, volume, side)
            logger.debug(f"Processed trade for {symbol}: vol={volume}, side={side}")

    async def process_orderbook(self, topic: str, data: Dict[str, Any]):
        """Обработать ордербук: рассчитать глубину ликвидности в 0.5% от lastPrice"""
        symbol = topic.split(".")[-1].upper()
        bids = data.get("b", [])
        asks = data.get("a", [])

        if not bids or not asks:
            logger.debug(f"No bids/asks for {symbol}")
            return

        # Get lastPrice from Redis.
        realtime_key = f"realtime:{symbol}"
        realtime_data = await self.storage.redis.hgetall(realtime_key)
        last_price = realtime_data.get("last_price")

        if last_price:
            last_price = float(last_price)
        else:
            # If unavailable, use the first bid price as the reference.
            last_price = float(bids[0][0])
            logger.debug(f"Using bid price as reference for {symbol}: {last_price}")

        # Calculate the 0.5% threshold.
        bid_threshold = last_price * 0.995
        ask_threshold = last_price * 1.005

        # Sum sizes for bids >= bid_threshold and asks <= ask_threshold.
        bid_depth = sum(
            float(size) for price, size in bids if float(price) >= bid_threshold
        )
        ask_depth = sum(
            float(size) for price, size in asks if float(price) <= ask_threshold
        )

        await self.storage.update_orderbook(symbol, bid_depth, ask_depth)
        logger.debug(
            f"Processed orderbook for {symbol}: bid_depth={bid_depth}, ask_depth={ask_depth}"
        )

    async def process_liquidation(self, topic: str, data: Any):
        """Process Bybit allLiquidation events. S is the liquidated position side."""
        events = data if isinstance(data, list) else [data]
        topic_symbol = topic.split(".")[-1].upper()
        for event in events:
            if not isinstance(event, dict):
                continue
            symbol = str(event.get("s") or topic_symbol).upper()
            position_side = str(event.get("S") or "").capitalize()
            price = float(event.get("p") or 0)
            quantity = float(event.get("v") or 0)
            timestamp_ms = float(
                event.get("T") or event.get("ts") or time.time() * 1000
            )
            if position_side not in {"Buy", "Sell"} or price <= 0 or quantity <= 0:
                logger.debug(f"Skipped malformed liquidation event: {event}")
                continue
            direction = self.liquidation_direction(position_side)
            raw_print = {
                "symbol": symbol,
                "ts_ms": timestamp_ms,
                "position_side": position_side,
                "direction": direction,
                "price": price,
                "qty": quantity,
                "usd_notional": price * quantity,
                "source": "live",
            }
            await self.storage.record_liquidation(
                symbol,
                position_side,
                price,
                quantity,
                timestamp_ms,
                LIQUIDATION_RETENTION_MINUTES,
            )
            self.process_liquidation_burst_print(raw_print)
            self.liquidation_message_count += 1
            logger.debug(
                f"Processed liquidation for {symbol}: side={position_side}, price={price}, qty={quantity}"
            )

    @staticmethod
    def liquidation_direction(position_side: str) -> str:
        if position_side == "Sell":
            return "SHORT_SQUEEZE"
        if position_side == "Buy":
            return "LONG_FLUSH"
        return "UNKNOWN"

    def process_liquidation_burst_print(self, raw_print: Dict[str, Any]) -> None:
        if not LIQUIDATION_BURST_ENABLED:
            return
        try:
            if LIQUIDATION_BURST_STORE_RAW_PRINTS:
                self.event_store.insert_raw_liquidation_print(raw_print)
            closed_bursts = self.liquidation_burst_aggregator.add_print(raw_print)
            self.persist_closed_liquidation_bursts(closed_bursts)
        except Exception:
            logger.exception(
                f"Failed to process liquidation burst print for {raw_print.get('symbol')}"
            )

    def persist_closed_liquidation_bursts(
        self, closed_bursts: List[Dict[str, Any]]
    ) -> None:
        for burst in closed_bursts:
            burst_id = self.event_store.insert_liquidation_burst(burst)
            self.liquidation_burst_aggregator.mark_persisted(burst, burst_id)
            logger.info(
                f"Liquidation burst stored {burst.get('symbol')} {burst.get('direction')} "
                f"total_liq={burst.get('total_liq_usd')} events={burst.get('event_count')}"
            )

    async def handle_message(self, message: str):
        """Обработать входящее сообщение от WebSocket"""
        try:
            data = json.loads(message)
            topic = data.get("topic", "")
            payload = data.get("data", {})
            if data.get("success") is False:
                self.subscription_error_count += 1
                await self.monitor.set_metric(
                    "subscription_errors", self.subscription_error_count
                )
                logger.error(f"Bybit subscription/control error: {data}")
                return
            if data.get("op") == "subscribe":
                logger.info(f"Bybit subscription response: {data}")
                return

            logger.debug(f"Received message for topic: {topic}")
            self.message_count += 1

            if topic.startswith("tickers."):
                await self.process_ticker(topic, payload)
            elif topic.startswith("publicTrade."):
                await self.process_public_trade(topic, payload)
            elif topic.startswith("orderbook.50."):
                await self.process_orderbook(topic, payload)
            elif topic.startswith("allLiquidation."):
                await self.process_liquidation(topic, payload)
            else:
                logger.debug(f"Unhandled topic: {topic}")

        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse message: {e}")
        except Exception as e:
            logger.error(f"Error processing message: {e}")

    async def handle_liquidation_message(self, message: str):
        try:
            data = json.loads(message)
            topic = data.get("topic", "")
            payload = data.get("data", {})
            if data.get("success") is False:
                self.liquidation_subscription_error_count += 1
                await self.monitor.set_metric(
                    "liquidation_subscription_errors",
                    self.liquidation_subscription_error_count,
                )
                logger.warning(f"Bybit liquidation subscription/control error: {data}")
                return
            if data.get("op") == "subscribe":
                logger.info(f"Bybit liquidation subscription response: {data}")
                return

            if topic.startswith("allLiquidation."):
                await self.process_liquidation(topic, payload)
            else:
                logger.debug(f"Unhandled liquidation stream topic: {topic}")
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse liquidation message: {e}")
        except Exception as e:
            logger.error(f"Error processing liquidation message: {e}")

    async def ping_loop(self, websocket):
        """Отправлять ping каждые 20 секунд для поддержания соединения"""
        last_minute_count = 0
        while True:
            await asyncio.sleep(10)
            try:
                await websocket.send(json.dumps({"op": "ping"}))
                logger.debug("Sent ping")
                # Send a heartbeat every 10 seconds.
                await self.monitor.heartbeat("Streamer")
                # Messages per minute metric.
                messages_per_minute = (
                    self.message_count - last_minute_count
                ) * 6  # Multiply by 6 to convert to per-minute.
                await self.monitor.set_metric("msgs_per_sec", messages_per_minute / 60)
                await self.monitor.set_metric(
                    "liquidation_events_received", self.liquidation_message_count
                )
                last_minute_count = self.message_count
            except Exception:
                logger.debug("Ping failed, connection likely closed")
                break

    async def liquidation_ping_loop(self, websocket):
        last_count = 0
        while True:
            await asyncio.sleep(10)
            try:
                await websocket.send(json.dumps({"op": "ping"}))
                events_per_minute = (self.liquidation_message_count - last_count) * 6
                await self.monitor.set_metric(
                    "liquidation_events_per_minute", events_per_minute
                )
                await self.monitor.set_metric(
                    "liquidation_events_received", self.liquidation_message_count
                )
                if LIQUIDATION_BURST_ENABLED:
                    self.persist_closed_liquidation_bursts(
                        self.liquidation_burst_aggregator.flush_expired()
                    )
                last_count = self.liquidation_message_count
            except Exception:
                logger.debug("Liquidation ping failed, connection likely closed")
                break

    async def run_spot_stream(self):
        """Основной цикл стриминга с авто-реконнектом"""
        while True:
            try:
                async with websockets.connect(self.uri) as websocket:
                    logger.info("Connected to Bybit WebSocket")
                    await self.subscribe_topics(websocket)

                    # Start the ping loop.
                    ping_task = asyncio.create_task(self.ping_loop(websocket))

                    # Process messages.
                    async for message in websocket:
                        await self.handle_message(message)

                    # Cancel ping when the connection closes.
                    ping_task.cancel()
                    try:
                        await ping_task
                    except asyncio.CancelledError:
                        pass
                    logger.warning("WebSocket connection closed")

            except websockets.exceptions.ConnectionClosed:
                logger.warning("Connection closed, reconnecting...")
            except Exception as e:
                logger.error(f"WebSocket error: {e}")

            # Exponential backoff.
            await asyncio.sleep(self.reconnect_delay)
            self.reconnect_delay = min(
                self.reconnect_delay * 2, self.max_reconnect_delay
            )

    async def run_liquidation_stream(self):
        while True:
            try:
                async with websockets.connect(self.liquidation_uri) as websocket:
                    logger.info("Connected to Bybit liquidation WebSocket")
                    await self.subscribe_liquidation_topics(websocket)

                    ping_task = asyncio.create_task(
                        self.liquidation_ping_loop(websocket)
                    )
                    async for message in websocket:
                        await self.handle_liquidation_message(message)

                    ping_task.cancel()
                    try:
                        await ping_task
                    except asyncio.CancelledError:
                        pass
                    if LIQUIDATION_BURST_ENABLED:
                        self.persist_closed_liquidation_bursts(
                            self.liquidation_burst_aggregator.close_all()
                        )
                    logger.warning("Liquidation WebSocket connection closed")
            except websockets.exceptions.ConnectionClosed:
                logger.warning("Liquidation connection closed, reconnecting...")
            except Exception as e:
                logger.error(f"Liquidation WebSocket error: {e}")

            await asyncio.sleep(self.liquidation_reconnect_delay)
            self.liquidation_reconnect_delay = min(
                self.liquidation_reconnect_delay * 2, self.max_reconnect_delay
            )

    async def run(self):
        if not LIQUIDATION_STREAM_ENABLED:
            await self.run_spot_stream()
            return
        await asyncio.gather(self.run_spot_stream(), self.run_liquidation_stream())


if __name__ == "__main__":
    stream = BybitDataStream()
    asyncio.run(stream.run())
