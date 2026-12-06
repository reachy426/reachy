"""瞬时断连退避：RemoteProtocolError 不再触发 300s 冷却，本轮可自动重试。"""
import asyncio
import unittest
from dataclasses import replace

import httpx

from brain.cloud_retry import is_transient, retry_delay
from brain.cloud_turn import resilient_cloud
from config import config

FAST = replace(config, cloud_transient_backoff=0.01, cloud_transient_max=0.02,
               cloud_first_token_timeout=1.0, cloud_stall_timeout=1.0)


class ClassifyTest(unittest.TestCase):
    def test_disconnect_is_transient(self):
        for exc in (httpx.RemoteProtocolError("Server disconnected"),
                    httpx.ReadError("read error"), httpx.ConnectError("offline"),
                    ConnectionResetError("reset")):
            self.assertTrue(is_transient(exc), exc)

    def test_service_errors_keep_long_cooldown(self):
        self.assertFalse(is_transient(ValueError("invalid SSE event")))
        self.assertFalse(is_transient(TimeoutError()))  # 首 token 慢 ≠ 断连，不重试
        self.assertEqual(retry_delay(ValueError("x"), 1, config), config.cloud_retry_after)
        self.assertGreaterEqual(retry_delay(ValueError("x"), 3, config), config.cloud_recover_after)

    def test_transient_backoff_is_short_and_capped(self):
        first = retry_delay(httpx.RemoteProtocolError("Server disconnected"), 1, config)
        self.assertGreaterEqual(first, 1.0)
        self.assertLessEqual(first, 2.0)
        delays = [retry_delay(httpx.ReadError("x"), n, config) for n in range(1, 6)]
        self.assertEqual(delays, sorted(delays))
        self.assertLessEqual(max(delays), 10.0)
        self.assertLessEqual(max(delays), config.cloud_transient_max)


class _Cloud:
    def __init__(self, script):
        self.script = script
        self.calls = 0

    async def stream(self, _messages):
        self.calls += 1
        for step in self.script[min(self.calls, len(self.script)) - 1]:
            if isinstance(step, Exception):
                raise step
            yield step


async def _drain(cloud):
    return [text async for text in resilient_cloud(cloud, [{"role": "user", "content": "hi"}],
                                                   FAST, False, None)]


class RetryTest(unittest.TestCase):
    def test_disconnect_retries_within_turn(self):
        cloud = _Cloud([[httpx.RemoteProtocolError("Server disconnected")], ["恢复了。"]])
        self.assertEqual(asyncio.run(_drain(cloud)), ["恢复了。"])
        self.assertEqual(cloud.calls, 2)

    def test_second_disconnect_propagates(self):
        cloud = _Cloud([[httpx.RemoteProtocolError("Server disconnected")]] * 3)
        with self.assertRaises(httpx.RemoteProtocolError):
            asyncio.run(_drain(cloud))
        self.assertEqual(cloud.calls, 2)  # 只重试一次

    def test_no_retry_after_text_emitted(self):
        cloud = _Cloud([["已经说了半句。", httpx.RemoteProtocolError("Server disconnected")]])
        with self.assertRaises(httpx.RemoteProtocolError):
            asyncio.run(_drain(cloud))
        self.assertEqual(cloud.calls, 1)

    def test_non_transient_not_retried(self):
        cloud = _Cloud([[ValueError("invalid SSE event")]])
        with self.assertRaises(ValueError):
            asyncio.run(_drain(cloud))
        self.assertEqual(cloud.calls, 1)


if __name__ == "__main__":
    unittest.main()
