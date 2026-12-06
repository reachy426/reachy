"""历史失败话术过滤：不进上下文，也不影响正常回复。"""
import asyncio
import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import httpx

from brain.chat import HybridChat
from brain.chat_api import CloudClient, LocalClient
from brain.memory import Memory
from brain.recall import FAILURE_MARKERS, is_tool_failure, prune
from brain.speak import stream_speak


def sse(*deltas):
    events = (f'data: {json.dumps({"choices": [{"delta": d}]})}\n\n' for d in deltas)
    return httpx.Response(200, text="".join(events) + "data: [DONE]\n\n")


class RecallTest(unittest.TestCase):
    def test_markers_cover_vision_and_search_failures(self):
        for text in ("还是看不到，摄像头没画面", "摄像头没有通", "搜索没通，我查不到",
                     "No picture from the camera", "camera unavailable right now"):
            with self.subTest(text=text):
                self.assertTrue(is_tool_failure(text))
        self.assertIn("没画面", FAILURE_MARKERS)

    def test_prune_drops_failed_assistant_replies_only(self):
        messages = [
            {"role": "system", "content": "你是小瑞"},
            {"role": "user", "content": "你手里拿的是什么"},
            {"role": "assistant", "content": "还是看不到，摄像头没画面。"},
            {"role": "assistant", "content": "我手里是马克杯。"},
            {"role": "user", "content": "摄像头没通吗"},
        ]
        kept = prune(messages)
        contents = [m["content"] for m in kept]
        self.assertEqual(len(kept), 4)
        self.assertNotIn("还是看不到，摄像头没画面。", contents)
        self.assertIn("我手里是马克杯。", contents)
        self.assertIn("摄像头没通吗", contents)  # 用户原话保留
        self.assertEqual(prune([]), [])


class CloudToolsLogTest(unittest.TestCase):
    def test_startup_logs_tool_list_including_see_camera(self):
        from dataclasses import replace

        from brain.chat_api import make_chat
        from config import config

        buffer = io.StringIO()
        with patch.dict("os.environ", {"DEEPSEEK_API_KEY": "test"}, clear=True), \
                patch("brain.chat_api.config", replace(config, llm_mode="auto")), \
                patch("brain.chat_api.vision_available", return_value=True), \
                contextlib.redirect_stdout(buffer):
            chat = make_chat()
        import asyncio

        asyncio.run(chat.close())
        line = buffer.getvalue()
        self.assertIn("[CLOUD] model=", line)
        self.assertIn("see_camera", line)


class StaleFailureToolTest(unittest.IsolatedAsyncioTestCase):
    async def test_stale_camera_failures_pruned_and_tool_still_sent(self):


        memory = Memory(Path("/nonexistent/profile.json"))
        memory.recent = [
            {"role": "user", "content": "你看得到我手里拿的是什么东西吗"},
            {"role": "assistant", "content": "还是看不到，摄像头没画面。"},
            {"role": "user", "content": "你打开摄像头"},
            {"role": "assistant", "content": "摄像头没通，看不到。"},
            {"role": "assistant", "content": "我手里是一个马克杯。"},
        ]
        requests, spoken = [], []

        def handler(request):
            body = json.loads(request.content)
            requests.append(body)
            if len(requests) == 1:
                return sse({"tool_calls": [{"index": 0, "id": "call_s", "function": {
                    "name": "see_camera", "arguments": '{"question":"手里是什么"}'}}]})
            return sse({"content": "你手里是一个马克杯。"})

        async def tts(text):
            spoken.append(text)
            if False:
                yield

        local = Mock(spec=LocalClient, model="local")
        capture = io.StringIO()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with patch("brain.chat_api._cloud_session", return_value=client), \
                    patch("brain.chat_api.vision_available", return_value=True), \
                    patch("brain.cloud_turn.vision_tool.look",
                          AsyncMock(return_value="一个马克杯")) as look, \
                    contextlib.redirect_stdout(capture):
                chat = HybridChat(mode="auto", local=local,
                                  cloud=CloudClient("test", "deepseek-chat"), memory=memory)
                await stream_speak(1, "你手里拿的是什么", chat, Mock(stream=tts), None,
                                   asyncio.Event(), lambda: True, Mock(), Mock())
        look.assert_awaited_once()
        self.assertEqual(spoken, ["你手里是一个马克杯。"])
        first = requests[0]
        self.assertIn("see_camera", [t["function"]["name"] for t in first["tools"]])
        joined = json.dumps(first["messages"], ensure_ascii=False)
        self.assertNotIn("还是看不到，摄像头没画面", joined)
        self.assertNotIn("摄像头没通", joined)
        self.assertIn("我手里是一个马克杯", joined)  # 正常历史保留
        self.assertIn("[TOOL] 调用 see_camera", capture.getvalue())


if __name__ == "__main__":
    unittest.main()
