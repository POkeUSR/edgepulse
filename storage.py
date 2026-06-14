import json
import time
from typing import Any, Dict

import redis.asyncio as redis

from config import (
    HISTORY_LIMIT_MINUTES,
    REDIS_DB,
    REDIS_HOST,
    REDIS_PASSWORD,
    REDIS_PORT,
    logger,
)
from data_quality import assess_context_quality


class RedisStorage:
    def __init__(self):
        try:
            self.redis = redis.Redis(
                host=REDIS_HOST,
                port=REDIS_PORT,
                db=REDIS_DB,
                password=REDIS_PASSWORD,
                decode_responses=True,
            )
            logger.info("Redis connection initialized successfully")
        except Exception as e:
            logger.error(f"Failed to initialize Redis connection: {e}")
            raise

    async def update_ticker(self, symbol: str, price: float) -> None:
        key = f"realtime:{symbol}"
        timestamp = time.time() * 1000
        try:
            async with self.redis.pipeline() as pipe:
                pipe.hset(key, "last_price", price)
                pipe.hset(key, "last_update", timestamp)
                await pipe.execute()
            logger.debug(f"Updated ticker for {symbol}: price={price}")
        except Exception as e:
            logger.error(f"Failed to update ticker for {symbol}: {e}")
            raise

    async def update_trades(self, symbol: str, volume: float, side: str) -> None:
        key = f"realtime:{symbol}"
        cvd_change = volume if side.lower() == "buy" else -volume
        try:
            async with self.redis.pipeline() as pipe:
                pipe.hincrbyfloat(key, "minute_vol", volume)
                pipe.hincrbyfloat(key, "total_cvd", cvd_change)
                await pipe.execute()
            logger.debug(
                f"Updated trades for {symbol}: volume={volume}, side={side}, cvd_change={cvd_change}"
            )
        except Exception as e:
            logger.error(f"Failed to update trades for {symbol}: {e}")
            raise

    async def update_orderbook(
        self, symbol: str, bid_depth_05: float, ask_depth_05: float
    ) -> None:
        key = f"realtime:{symbol}"
        try:
            async with self.redis.pipeline() as pipe:
                pipe.hset(key, "bid_depth", bid_depth_05)
                pipe.hset(key, "ask_depth", ask_depth_05)
                await pipe.execute()
            logger.debug(
                f"Updated orderbook for {symbol}: bid={bid_depth_05}, ask={ask_depth_05}"
            )
        except Exception as e:
            logger.error(f"Failed to update orderbook for {symbol}: {e}")
            raise

    async def update_liquidations(self, symbol: str, side: str, amount: float) -> None:
        key = f"realtime:{symbol}"
        counter_key = "liquidations"
        try:
            async with self.redis.pipeline() as pipe:
                pipe.hincrbyfloat(key, counter_key, amount)
                await pipe.execute()
            logger.debug(
                f"Updated liquidations for {symbol}: side={side}, amount={amount}"
            )
        except Exception as e:
            logger.error(f"Failed to update liquidations for {symbol}: {e}")
            raise

    async def record_liquidation(
        self,
        symbol: str,
        position_side: str,
        price: float,
        quantity: float,
        timestamp_ms: float,
        retention_minutes: int,
    ) -> None:
        notional_usd = price * quantity
        key = f"liq:events:{symbol}"
        event = {
            "symbol": symbol,
            "position_side": position_side,
            "price": price,
            "quantity": quantity,
            "notional_usd": notional_usd,
            "timestamp_ms": timestamp_ms,
        }
        member = f"{int(timestamp_ms)}:{position_side}:{price}:{quantity}"
        cutoff_ms = timestamp_ms - retention_minutes * 60 * 1000
        try:
            async with self.redis.pipeline() as pipe:
                pipe.zadd(key, {json.dumps(event, separators=(",", ":")): timestamp_ms})
                pipe.zremrangebyscore(key, 0, cutoff_ms)
                pipe.expire(key, max(60, retention_minutes * 60 * 2))
                pipe.hincrbyfloat(f"realtime:{symbol}", "liquidations", notional_usd)
                pipe.hset(f"realtime:{symbol}", "liquidation_update", timestamp_ms)
                pipe.hset(f"realtime:{symbol}", "last_liquidation_member", member)
                await pipe.execute()
            logger.debug(
                f"Recorded liquidation for {symbol}: side={position_side}, notional={notional_usd}"
            )
        except Exception as e:
            logger.error(f"Failed to record liquidation for {symbol}: {e}")
            raise

    async def get_liquidation_context(
        self, symbol: str, window_minutes: int
    ) -> Dict[str, Any]:
        key = f"liq:events:{symbol}"
        now_ms = time.time() * 1000
        cutoff_ms = now_ms - window_minutes * 60 * 1000
        try:
            raw_events = await self.redis.zrangebyscore(key, cutoff_ms, now_ms)
            long_liq_usd = 0.0
            short_liq_usd = 0.0
            latest_timestamp_ms = None
            event_count = 0
            for raw in raw_events:
                try:
                    event = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                notional = float(event.get("notional_usd") or 0)
                side = str(event.get("position_side") or "").lower()
                if side == "buy":
                    long_liq_usd += notional
                elif side == "sell":
                    short_liq_usd += notional
                else:
                    continue
                event_count += 1
                timestamp = float(event.get("timestamp_ms") or 0)
                latest_timestamp_ms = max(latest_timestamp_ms or 0, timestamp)

            return {
                "symbol": symbol,
                "window_minutes": window_minutes,
                "long_liq_usd": long_liq_usd,
                "short_liq_usd": short_liq_usd,
                "total_liq_usd": long_liq_usd + short_liq_usd,
                "event_count": event_count,
                "latest_timestamp_ms": latest_timestamp_ms,
            }
        except Exception as e:
            logger.error(f"Failed to get liquidation context for {symbol}: {e}")
            raise

    async def update_open_interest(self, symbol: str, open_interest: float) -> None:
        key = f"realtime:{symbol}"
        try:
            async with self.redis.pipeline() as pipe:
                pipe.hset(key, "open_interest", open_interest)
                pipe.hset(key, "open_interest_update", time.time() * 1000)
                await pipe.execute()
        except Exception as e:
            logger.error(f"Failed to update open interest for {symbol}: {e}")
            raise

    async def push_history(self, symbol: str, price: float, volume: float) -> None:
        try:
            async with self.redis.pipeline() as pipe:
                for key, value in self.history_points(symbol, price, volume, 0).items():
                    pipe.rpush(key, value)
                    pipe.ltrim(key, -HISTORY_LIMIT_MINUTES, -1)
                await pipe.execute()
            logger.debug(f"Pushed history for {symbol}: price={price}, volume={volume}")
        except Exception as e:
            logger.error(f"Failed to push history for {symbol}: {e}")
            raise

    def history_points(
        self, symbol: str, price: float, volume: float, open_interest: float
    ) -> Dict[str, float]:
        timestamp = time.time() * 1000
        return {
            f"hist:timestamp:{symbol}": timestamp,
            f"hist:price:{symbol}": price,
            f"hist:close:{symbol}": price,
            f"hist:high:{symbol}": price,
            f"hist:low:{symbol}": price,
            f"hist:vol:{symbol}": volume,
            f"hist:quote_vol:{symbol}": price * volume,
            f"hist:open_interest:{symbol}": open_interest,
        }

    async def rollover_minute(self, symbol: str) -> bool:
        """Append current realtime price/volume to history and reset minute volume."""
        realtime_key = f"realtime:{symbol}"
        keys = [
            realtime_key,
            f"hist:price:{symbol}",
            f"hist:vol:{symbol}",
            f"hist:close:{symbol}",
            f"hist:high:{symbol}",
            f"hist:low:{symbol}",
            f"hist:quote_vol:{symbol}",
            f"hist:open_interest:{symbol}",
            f"hist:timestamp:{symbol}",
        ]
        script = """
        local realtime_key = KEYS[1]
        local price_key = KEYS[2]
        local vol_key = KEYS[3]
        local close_key = KEYS[4]
        local high_key = KEYS[5]
        local low_key = KEYS[6]
        local quote_vol_key = KEYS[7]
        local oi_key = KEYS[8]
        local timestamp_key = KEYS[9]
        local history_limit = tonumber(ARGV[1])
        local timestamp = ARGV[2]
        local price = redis.call('HGET', realtime_key, 'last_price')
        if not price then
            return 0
        end
        local volume = redis.call('HGET', realtime_key, 'minute_vol') or '0'
        local open_interest = redis.call('HGET', realtime_key, 'open_interest') or '0'
        local quote_volume = tostring(tonumber(price) * tonumber(volume))
        redis.call('RPUSH', price_key, price)
        redis.call('RPUSH', vol_key, volume)
        redis.call('RPUSH', close_key, price)
        redis.call('RPUSH', high_key, price)
        redis.call('RPUSH', low_key, price)
        redis.call('RPUSH', quote_vol_key, quote_volume)
        redis.call('RPUSH', oi_key, open_interest)
        redis.call('RPUSH', timestamp_key, timestamp)
        redis.call('LTRIM', price_key, -history_limit, -1)
        redis.call('LTRIM', vol_key, -history_limit, -1)
        redis.call('LTRIM', close_key, -history_limit, -1)
        redis.call('LTRIM', high_key, -history_limit, -1)
        redis.call('LTRIM', low_key, -history_limit, -1)
        redis.call('LTRIM', quote_vol_key, -history_limit, -1)
        redis.call('LTRIM', oi_key, -history_limit, -1)
        redis.call('LTRIM', timestamp_key, -history_limit, -1)
        redis.call('HSET', realtime_key, 'minute_vol', '0')
        return 1
        """
        try:
            updated = await self.redis.eval(
                script, len(keys), *keys, HISTORY_LIMIT_MINUTES, time.time() * 1000
            )
            if updated:
                logger.debug(f"Rolled over minute history for {symbol}")
            return bool(updated)
        except Exception as e:
            logger.error(f"Failed to roll over minute history for {symbol}: {e}")
            raise

    async def get_context(self, symbol: str) -> Dict[str, Any]:
        realtime_key = f"realtime:{symbol}"
        list_keys = {
            "prices": f"hist:price:{symbol}",
            "volumes": f"hist:vol:{symbol}",
            "closes": f"hist:close:{symbol}",
            "highs": f"hist:high:{symbol}",
            "lows": f"hist:low:{symbol}",
            "quote_volumes": f"hist:quote_vol:{symbol}",
            "open_interests": f"hist:open_interest:{symbol}",
            "timestamps": f"hist:timestamp:{symbol}",
        }
        try:
            async with self.redis.pipeline() as pipe:
                pipe.hgetall(realtime_key)
                for key in list_keys.values():
                    pipe.lrange(key, 0, -1)
                results = await pipe.execute()

            context = {"realtime": {}}
            realtime_data = results[0]
            for index, name in enumerate(list_keys, start=1):
                context[name] = [float(value) for value in results[index]]

            if not context["closes"]:
                context["closes"] = context["prices"]
            if not context["highs"]:
                context["highs"] = context["prices"]
            if not context["lows"]:
                context["lows"] = context["prices"]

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
            for key, value in realtime_data.items():
                context["realtime"][key] = (
                    float(value) if key in numeric_fields else value
                )

            context["quality"] = assess_context_quality(symbol, context)

            logger.debug(f"Retrieved context for {symbol}")
            return context
        except Exception as e:
            logger.error(f"Failed to get context for {symbol}: {e}")
            raise
