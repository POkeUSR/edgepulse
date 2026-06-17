import unittest
from unittest.mock import patch, AsyncMock, MagicMock
import asyncio
from data_stream import BybitDataStream


class TestBybitDataStream(unittest.TestCase):
    def setUp(self):
        with (
            patch("data_stream.RedisStorage"),
            patch("data_stream.SystemMonitor"),
            patch("data_stream.EventStore"),
        ):
            self.streamer = BybitDataStream()

    async def async_test_subscribe(self):
        self.streamer.monitor.set_metric = AsyncMock()
        with (
            patch("data_stream.websockets.connect") as mock_ws,
            patch("data_stream.asyncio.sleep", new_callable=AsyncMock),
        ):
            mock_websocket = AsyncMock()
            mock_ws.return_value.__aenter__.return_value = mock_websocket
            await self.streamer.subscribe_topics(mock_websocket)
            mock_websocket.send.assert_called()

    def test_subscribe_topics(self):
        asyncio.run(self.async_test_subscribe())

    async def async_test_subscribe_liquidation_filters_linear_symbols(self):
        self.streamer.symbols = ["BTCUSDT", "ETHBTC", "XRPUSDC", "SOLUSDT"]
        self.streamer.monitor.set_metric = AsyncMock()
        self.streamer.fetch_linear_symbols = AsyncMock(
            return_value={"BTCUSDT", "SOLUSDT"}
        )
        mock_websocket = AsyncMock()

        with patch("data_stream.asyncio.sleep", new_callable=AsyncMock):
            await self.streamer.subscribe_liquidation_topics(mock_websocket)

        sent_payloads = [call.args[0] for call in mock_websocket.send.await_args_list]
        self.assertEqual(len(sent_payloads), 2)
        self.assertIn('"allLiquidation.BTCUSDT"', sent_payloads[0])
        self.assertIn('"allLiquidation.SOLUSDT"', sent_payloads[1])

    def test_subscribe_liquidation_filters_linear_symbols(self):
        asyncio.run(self.async_test_subscribe_liquidation_filters_linear_symbols())

    async def async_test_liquidation_symbols_fallback_to_usdt(self):
        self.streamer.symbols = ["BTCUSDT", "ETHBTC", "XRPUSDC", "SOLUSDT"]
        self.streamer.fetch_linear_symbols = AsyncMock(return_value=set())

        symbols = await self.streamer.get_liquidation_symbols()

        self.assertEqual(symbols, ["BTCUSDT", "SOLUSDT"])

    def test_liquidation_symbols_fallback_to_usdt(self):
        asyncio.run(self.async_test_liquidation_symbols_fallback_to_usdt())

    async def async_test_process_liquidation(self):
        self.streamer.storage.record_liquidation = AsyncMock()
        await self.streamer.process_liquidation(
            "allLiquidation.SOLUSDT",
            [{"s": "SOLUSDT", "S": "Sell", "p": "10", "v": "2", "T": 1234567890000}],
        )

        self.streamer.storage.record_liquidation.assert_awaited_once()
        args = self.streamer.storage.record_liquidation.await_args.args
        self.assertEqual(args[0], "SOLUSDT")
        self.assertEqual(args[1], "Sell")
        self.assertEqual(args[2], 10.0)
        self.assertEqual(args[3], 2.0)
        self.assertEqual(args[4], 1234567890000.0)
        self.assertEqual(self.streamer.liquidation_message_count, 1)
        self.streamer.event_store.insert_raw_liquidation_print.assert_called_once()
        raw_print = (
            self.streamer.event_store.insert_raw_liquidation_print.call_args.args[0]
        )
        self.assertEqual(raw_print["symbol"], "SOLUSDT")
        self.assertEqual(raw_print["position_side"], "Sell")
        self.assertEqual(raw_print["direction"], "SHORT_SQUEEZE")
        self.assertEqual(raw_print["usd_notional"], 20.0)

    def test_process_liquidation(self):
        asyncio.run(self.async_test_process_liquidation())

    def test_persist_closed_liquidation_bursts_marks_parent_id(self):
        self.streamer.event_store.insert_liquidation_burst = MagicMock(return_value=42)
        self.streamer.liquidation_burst_aggregator.mark_persisted = MagicMock()
        burst = {
            "symbol": "BTCUSDT",
            "direction": "SHORT_SQUEEZE",
            "burst_start_ts_ms": 1000.0,
            "burst_end_ts_ms": 2000.0,
            "total_liq_usd": 10000.0,
            "event_count": 2,
        }

        self.streamer.persist_closed_liquidation_bursts([burst])

        self.streamer.event_store.insert_liquidation_burst.assert_called_once_with(
            burst
        )
        self.streamer.liquidation_burst_aggregator.mark_persisted.assert_called_once_with(
            burst, 42
        )

    async def async_test_spot_subscription_error_sets_metric(self):
        self.streamer.monitor.set_metric = AsyncMock()

        await self.streamer.handle_message(
            '{"success": false, "op": "subscribe", "ret_msg": "invalid topic"}'
        )

        self.assertEqual(self.streamer.subscription_error_count, 1)
        self.streamer.monitor.set_metric.assert_awaited_once_with(
            "subscription_errors", 1
        )

    def test_spot_subscription_error_sets_metric(self):
        asyncio.run(self.async_test_spot_subscription_error_sets_metric())

    async def async_test_liquidation_subscription_error_sets_metric(self):
        self.streamer.monitor.set_metric = AsyncMock()

        await self.streamer.handle_liquidation_message(
            '{"success": false, "op": "subscribe", "ret_msg": "invalid topic"}'
        )

        self.assertEqual(self.streamer.liquidation_subscription_error_count, 1)
        self.streamer.monitor.set_metric.assert_awaited_once_with(
            "liquidation_subscription_errors", 1
        )

    def test_liquidation_subscription_error_sets_metric(self):
        asyncio.run(self.async_test_liquidation_subscription_error_sets_metric())


if __name__ == "__main__":
    unittest.main()
