import json
import time
from typing import Any, Dict, Iterable, Optional

import aiohttp

from config import CMC_API_KEY, CMC_CONTEXT_ENABLED, CMC_CONTEXT_TTL_SECONDS, logger


STABLE_SUFFIXES = ("USDT", "USDC", "USD", "BTC", "ETH")


def base_asset(symbol: str) -> str:
    value = str(symbol or "").upper().strip()
    for suffix in STABLE_SUFFIXES:
        if value.endswith(suffix) and len(value) > len(suffix):
            return value[: -len(suffix)]
    return value


def market_cap_bucket(market_cap: float) -> str:
    if market_cap >= 10_000_000_000:
        return "10b+"
    if market_cap >= 1_000_000_000:
        return "1-10b"
    if market_cap >= 100_000_000:
        return "100m-1b"
    if market_cap >= 10_000_000:
        return "10-100m"
    if market_cap > 0:
        return "<10m"
    return "unknown"


class CoinMarketCapContext:
    def __init__(
        self,
        redis_client: Any,
        api_key: Optional[str] = CMC_API_KEY,
        ttl_seconds: int = CMC_CONTEXT_TTL_SECONDS,
        enabled: bool = CMC_CONTEXT_ENABLED,
    ):
        self.redis = redis_client
        self.api_key = api_key
        self.ttl_seconds = ttl_seconds
        self.enabled = enabled

    @staticmethod
    def cache_key(symbol: str) -> str:
        return f"cmc:context:{symbol.upper()}"

    async def get_cached_context(self, symbol: str) -> Dict[str, Any]:
        raw = await self.redis.get(self.cache_key(symbol))
        if not raw:
            return {}
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {}

    async def cache_context(self, symbol: str, context: Dict[str, Any]) -> None:
        await self.redis.set(
            self.cache_key(symbol),
            json.dumps(context, separators=(",", ":")),
            ex=max(1, self.ttl_seconds),
        )

    async def get_context(self, symbol: str) -> Dict[str, Any]:
        cached = await self.get_cached_context(symbol)
        if cached:
            return cached
        if not self.enabled or not self.api_key:
            return {}

        context = await self.fetch_context(symbol)
        if context:
            await self.cache_context(symbol, context)
        return context

    async def warm_cache(self, symbols: Iterable[str]) -> None:
        if not self.enabled or not self.api_key:
            return
        for symbol in symbols:
            try:
                await self.get_context(symbol)
            except Exception as exc:
                logger.debug(f"CMC context warmup failed for {symbol}: {exc}")

    async def fetch_context(self, symbol: str) -> Dict[str, Any]:
        asset = base_asset(symbol)
        url = "https://pro-api.coinmarketcap.com/v2/cryptocurrency/quotes/latest"
        params = {"symbol": asset, "convert": "USD"}
        headers = {"X-CMC_PRO_API_KEY": self.api_key, "Accept": "application/json"}
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, params=params, headers=headers) as response:
                payload = await response.json(content_type=None)
                if response.status >= 400:
                    message = payload.get("status", {}).get("error_message", payload)
                    raise RuntimeError(f"CMC API error {response.status}: {message}")

        entries = payload.get("data", {}).get(asset)
        if isinstance(entries, list):
            entry = entries[0] if entries else {}
        elif isinstance(entries, dict):
            entry = entries
        else:
            entry = {}

        quote = (entry.get("quote") or {}).get("USD") or {}
        market_cap = float(quote.get("market_cap") or 0)
        return {
            "symbol": symbol.upper(),
            "base_asset": asset,
            "market_cap": market_cap,
            "cmc_rank": entry.get("cmc_rank"),
            "volume_24h": float(quote.get("volume_24h") or 0),
            "percent_change_24h": float(quote.get("percent_change_24h") or 0),
            "circulating_supply": float(entry.get("circulating_supply") or 0),
            "market_cap_bucket": market_cap_bucket(market_cap),
            "updated_at_ms": time.time() * 1000,
        }
