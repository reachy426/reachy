import asyncio
import json
import unittest
from dataclasses import replace
from unittest.mock import AsyncMock, Mock, patch

import httpx

from brain.chat import HybridChat
from brain.chat_api import (
    CloudClient,
    CloudStreamError,
    LocalClient,
    close_cloud_session,
    make_chat,
)
from config import config


class HybridTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.cloud = Mock(spec=CloudClient, model="cloud")
        self.local = Mock(spec=LocalClient, model="local")
        self.chat = HybridChat(mode="auto", cloud=self.cloud, local=self.local)
        self.local.stream.side_effect = self.local_answer

    @staticmethod
    async def local_answer(_):
        yield "本地回答。"

    async def ask(self, text="你好"):
        return [s async for s in self.chat.stream_sentences(text)]

    async def test_first_visible_text_timeout_closes_request_and_falls_back(self):
        closed = asyncio.Event()

        async def muted(_):
            try:
                yield "[nod] "
                await asyncio.Future()
            finally:
                closed.set()

        self.cloud.stream.side_effect = muted
        with patch("brain.chat.config", replace(config, cloud_first_token_timeout=0.01)):
            self.assertEqual(await self.ask(), ["本地回答。"])
            self.assertEqual(await self.ask("再解释一下"), [])  # Identical local reply is deduped.
        self.assertEqual(self.local.stream.call_count, 2)
        self.assertTrue(closed.is_set())
        self.cloud.stream.assert_called_once()
        self.assertEqual(self.chat._messages[2]["content"], "本地回答。")

    async def test_disconnect_before_first_segment_does_not_commit_cloud_text(self):
        async def disconnected(_):
            yield "还没说完"
            raise httpx.ReadError("offline")

        self.cloud.stream.side_effect = disconnected
        self.assertEqual(await self.ask(), ["本地回答。"])
        self.assertNotIn("还没说完", str(self.chat._messages))

    async def test_stall_after_first_segment_truncates_no_replay(self):
        async def stalled(_):
            yield "[no"
            yield "d]这是很长的第一句。"
            yield "没有播出的半句"
            await asyncio.Future()

        self.cloud.stream.side_effect = stalled
        with patch("brain.chat.config", replace(config, cloud_stall_timeout=0.01)):
            self.assertEqual(await self.ask(), ["这是很长的第一句。"])
        self.local.stream.assert_not_called()
        self.assertEqual(self.chat.engine, "cloud")
        self.assertEqual(await self.ask("那后来呢"), ["本地回答。"])
        self.assertEqual(self.chat.engine, "local")
        sent = self.local.stream.call_args.args[0]
        self.assertEqual(sent[2]["content"], "这是很长的第一句。")
        self.assertNotIn("没有播出", str(sent))
        self.assertNotIn("[nod]", str(sent[1:]))

    async def test_smooth_stream_can_outlast_stall_timeout(self):
        async def steady(_):
            for i in range(8):
                await asyncio.sleep(0.012)
                yield f"这是一段第{i}句。"

        self.cloud.stream.side_effect = steady
        with patch("brain.chat.config", replace(config, cloud_stall_timeout=0.075)):
            self.assertEqual(len(await self.ask()), 8)
        self.local.stream.assert_not_called()

    async def test_transient_disconnect_uses_short_backoff_then_recovers(self):
        async def disconnected(_):
            if self.cloud.stream.call_count <= 2:
                raise httpx.ConnectError("offline")
            yield "网络恢复了。"

        self.cloud.stream.side_effect = disconnected
        with patch("brain.chat.config", replace(config, cloud_transient_backoff=0.05,
                                                cloud_transient_max=0.1)):
            assert await self.ask("问0") == ["本地回答。"]
            cooldown = self.chat._retry_at - asyncio.get_running_loop().time()
            self.assertLessEqual(cooldown, 0.1)          # 不再哑火 300s
            assert await self.ask("问1") == []
            self.chat._retry_at = 0                      # 模拟退避已过
            assert await self.ask("半开试探") == ["网络恢复了。"]
        self.assertEqual((self.chat._failures, self.chat._retry_at), (0, 0.0))

    async def test_service_error_keeps_long_cooldown(self):
        from brain.chat_api import CloudStreamError

        with patch("brain.chat.config", replace(config, cloud_retry_after=300)):
            self.chat._cloud_failed(CloudStreamError("invalid SSE event"))
        self.assertGreaterEqual(self.chat._retry_at - asyncio.get_running_loop().time(), 299)

    async def test_probe_failure_and_forced_modes(self):
        self.cloud.probe.side_effect = httpx.ConnectError("offline")
        with self.assertLogs("brain.chat", "WARNING"):
            await self.chat.warmup()
        self.cloud.probe.assert_awaited_once()
        self.local.probe.assert_awaited_once()
        self.assertEqual(await self.ask(), ["本地回答。"])
        self.chat = HybridChat(mode="local", cloud=self.cloud, local=self.local)
        self.assertEqual(await self.ask(), ["本地回答。"])
        self.cloud.stream.assert_not_called()
        self.chat = HybridChat(mode="cloud", cloud=self.cloud, local=self.local)
        self.cloud.stream.side_effect = httpx.ConnectError("offline")
        with self.assertRaises(httpx.ConnectError):
            await self.ask()
        self.assertEqual(self.local.stream.call_count, 2)

    async def test_factory_auto_without_key(self):
        with patch.dict("os.environ", {}, clear=True), patch("brain.chat_api.config", replace(config, llm_mode="auto")):
            chat = make_chat()
        self.addAsyncCleanup(chat.close)
        self.assertIsNone(chat._cloud)
        with patch.dict("os.environ", {}, clear=True), patch("brain.chat_api.config", replace(config, llm_mode="cloud")), \
                self.assertRaisesRegex(ValueError, "DEEPSEEK_API_KEY"):
            make_chat()

    async def test_shared_http2_client_and_sse_completion(self):
        self.addAsyncCleanup(close_cloud_session)
        requests = []

        def handler(request):
            body = json.loads(request.content)
            requests.append(body)
            if not body["stream"]:
                return httpx.Response(200, json={"choices": [{}]})
            stop = "data: [DONE]\n\n" if len(requests) == 2 else ""
            data = 'data: {"choices":[{"delta":{"content":"hello"}}]}\n\n'
            return httpx.Response(200, text=": heartbeat\n\n" + data + stop)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as session:
            with patch("brain.chat_api.find_spec", return_value=object()), patch("brain.chat_api._cloud_http", None), patch(
                "brain.chat_api.httpx.AsyncClient", return_value=session,
            ) as factory:
                await CloudClient("test").probe()
                self.assertEqual([s async for s in CloudClient("test").stream([])], ["hello"])
                with self.assertRaisesRegex(CloudStreamError, r"without \[DONE\]"):
                    _ = [s async for s in CloudClient("test").stream([])]
                factory.assert_called_once()
                self.assertTrue(factory.call_args.kwargs["http2"])
        self.assertEqual(requests[0]["max_tokens"], 1)

    async def test_explicit_cloud_and_local_temperature(self):
        self.assertEqual(CloudClient("test")._body([], stream=True)["temperature"], 0.65)
        local = LocalClient("http://127.0.0.1:8080/v1", "4b")
        self.addAsyncCleanup(local.close)

        async def chunks():
            yield Mock(choices=[Mock(delta=Mock(content="你好"))])

        create = AsyncMock(side_effect=lambda **_: chunks())
        with patch.object(local.client.chat.completions, "create", create):
            self.assertEqual([s async for s in local.stream([])], ["你好"])
            self.assertEqual(create.call_args.kwargs["temperature"], 0.5)
            with patch("brain.chat_api.config", replace(config, local_temperature=0.42, cloud_temperature=0.61)):
                self.assertEqual(CloudClient("test")._body([], stream=True)["temperature"], 0.61)
                self.assertEqual([s async for s in local.stream([])], ["你好"])
                self.assertEqual(create.call_args.kwargs["temperature"], 0.42)
