import asyncio
import inspect
import os
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

import httpx
from openai import APIConnectionError

from brain.chat import _LOCAL_DOWN, HybridChat
from brain.chat_api import CloudClient, LocalClient
from brain.cloud_turn import _timed
from config import Settings, _float, config


class FailoverTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.cloud = Mock(spec=CloudClient, model="cloud")
        self.local = Mock(spec=LocalClient, model="local")
        self.chat = HybridChat(mode="auto", cloud=self.cloud, local=self.local)

    async def ask(self, text="你好"):
        return [s async for s in self.chat.stream_sentences(text)]

    def test_first_token_default_is_three_seconds_and_env_overrides(self):
        self.assertIn('_float("CLOUD_FIRST_TOKEN_TIMEOUT", 3.0)', inspect.getsource(Settings))
        with patch.dict(os.environ, {"CLOUD_FIRST_TOKEN_TIMEOUT": "2.25"}):
            self.assertEqual(_float("CLOUD_FIRST_TOKEN_TIMEOUT", 3.0), 2.25)
        with patch.dict(os.environ, {"CLOUD_FIRST_TOKEN_TIMEOUT": ""}):
            self.assertEqual(_float("CLOUD_FIRST_TOKEN_TIMEOUT", 3.0), 3.0)

    async def test_tool_delta_counts_as_progress_past_first_token_budget(self):
        async def chunks():
            yield {"tool_calls": [{"index": 0, "id": "c", "function": {"name": "web_search", "arguments": ""}}]}
            await asyncio.sleep(0.05)
            yield {"content": "结果。"}

        settings = replace(config, cloud_first_token_timeout=0.01, cloud_stall_timeout=0.2)
        calls: dict = {}
        text = [delta async for delta in _timed(chunks(), settings, False, calls=calls)]
        self.assertEqual(text, ["结果。"])
        self.assertIn(0, calls)

    async def test_local_connection_failure_does_not_stick_and_success_does(self):
        self.cloud.stream.side_effect = TimeoutError("slow")
        self.assertIn(APIConnectionError, _LOCAL_DOWN)
        self.local.stream.side_effect = httpx.ConnectError("offline")
        with patch("brain.chat.config", replace(config, cloud_retry_after=300)), \
                self.assertLogs("brain.chat", "WARNING") as logs, self.assertRaises(httpx.ConnectError):
            await self.ask()
        self.assertEqual((self.chat._failures, self.chat._retry_at), (0, 0.0))
        self.assertTrue(any("next turn will try cloud" in line for line in logs.output))

        async def cloud_ok(_):
            yield "云端恢复。"

        self.cloud.stream.side_effect = cloud_ok
        self.assertEqual(await self.ask("再问"), ["云端恢复。"])
        self.assertEqual(self.cloud.stream.call_count, 2)

        self.cloud.stream.side_effect = TimeoutError("slow")

        answers = iter(["本地回答。", "仍在本地。"])

        async def local_ok(_):
            yield next(answers)

        self.local.stream.side_effect = local_ok
        with patch("brain.chat.config", replace(config, cloud_retry_after=300)):
            self.assertEqual(await self.ask("本地成功"), ["本地回答。"])
            self.assertGreater(self.chat._retry_at - asyncio.get_running_loop().time(), 250)
            self.assertEqual(await self.ask("冷却中"), ["仍在本地。"])
        self.assertEqual(self.cloud.stream.call_count, 3)
