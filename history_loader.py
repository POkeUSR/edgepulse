import redis
import ccxt
import asyncio
from config import (
    HISTORY_LIMIT_MINUTES,
    SYMBOLS,
    REDIS_HOST,
    REDIS_PORT,
    REDIS_DB,
    REDIS_PASSWORD,
    BYBIT_API_KEY,
    BYBIT_API_SECRET,
    BYBIT_TESTNET,
    logger,
)


class HistoryLoader:
    def __init__(self):
        self.redis_client = redis.Redis(
            host=REDIS_HOST,
            port=REDIS_PORT,
            db=REDIS_DB,
            password=REDIS_PASSWORD,
            decode_responses=True,
        )
        self.exchange = ccxt.bybit(
            {
                "apiKey": BYBIT_API_KEY,
                "secret": BYBIT_API_SECRET,
                "enableRateLimit": True,
                "testnet": BYBIT_TESTNET,
            }
        )
        self.symbols = SYMBOLS

    async def fetch_and_store_history(self, symbol: str):
        """Fetch recent 1m OHLCV data and store it in Redis."""
        try:
            ohlcv = self.exchange.fetch_ohlcv(
                symbol, "1m", limit=HISTORY_LIMIT_MINUTES
            )
            if not ohlcv:
                logger.warning(f"No data fetched for {symbol}")
                return

            opens = [candle[1] for candle in ohlcv]
            timestamps = [candle[0] for candle in ohlcv]
            highs = [candle[2] for candle in ohlcv]
            lows = [candle[3] for candle in ohlcv]
            closes = [candle[4] for candle in ohlcv]
            volumes = [candle[5] for candle in ohlcv]
            quote_volumes = [close * volume for close, volume in zip(closes, volumes)]
            open_interests = [0 for _ in ohlcv]

            history = {
                f"hist:timestamp:{symbol}": timestamps,
                f"hist:open:{symbol}": opens,
                f"hist:price:{symbol}": closes,
                f"hist:close:{symbol}": closes,
                f"hist:high:{symbol}": highs,
                f"hist:low:{symbol}": lows,
                f"hist:vol:{symbol}": volumes,
                f"hist:quote_vol:{symbol}": quote_volumes,
                f"hist:open_interest:{symbol}": open_interests,
            }

            pipe = self.redis_client.pipeline()
            for key, values in history.items():
                pipe.delete(key)
                if values:
                    pipe.rpush(key, *values[-HISTORY_LIMIT_MINUTES:])
                    pipe.ltrim(key, -HISTORY_LIMIT_MINUTES, -1)
            pipe.execute()

            logger.info(f"Stored {len(closes)} OHLCV data points for {symbol}")

        except Exception as e:
            logger.error(f"Failed to fetch/store data for {symbol}: {e}")

    async def load_all_histories(self):
        """Load history for all symbols."""
        logger.info("Starting history loading for all symbols")
        for symbol in self.symbols:
            await self.fetch_and_store_history(symbol)
            # Small delay to respect rate limits
            await asyncio.sleep(0.1)
        logger.info("History loading completed")


if __name__ == "__main__":
    loader = HistoryLoader()
    loader.load_all_histories()
