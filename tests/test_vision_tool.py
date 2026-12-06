"""see_camera：按需单帧、缩放编码、缺 Key 降级、VLM 失败不崩。"""
import contextlib
import io
import json
import unittest
from dataclasses import replace
from typing import cast
from unittest.mock import patch

import httpx

from brain import vision_tool
from config import config


class _Eyes:
    def __init__(self, jpeg=None):
        self.jpeg = jpeg

    def snapshot_jpeg(self, max_side=768):
        return self.jpeg


class _Tracker:
    def __init__(self, jpeg=None):
        self._eyes = _Eyes(jpeg)


def _stdout(call):
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        result = call()
    return result, buffer.getvalue()


class VisionToolTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.ready = replace(config, vlm_enabled=True, vlm_api_key="test-key",
                             vlm_model="qwen-vl-plus", vlm_base_url="https://vlm.example/v1")

    def test_static_prompt_and_tool_forbid_stale_camera_failures(self):
        prompt = vision_tool.VISION_PROMPT
        description = cast(dict, vision_tool.SEE_CAMERA["function"])["description"]
        for text in (prompt, description):
            self.assertIn("每次", text)
            self.assertIn("see_camera", prompt)
        self.assertIn("旧记录", prompt)
        self.assertIn("旧结果", description)
        self.assertIn("没画面", prompt)

    def test_available_requires_key_model_and_tracker(self):
        with patch("brain.vision_tool.config", replace(self.ready, vlm_api_key="")), \
                patch("brain.vision_tool._TRACKER", _Tracker(b"\xff\xd8")):
            self.assertFalse(vision_tool.available())
        with patch("brain.vision_tool.config", self.ready), patch("brain.vision_tool._TRACKER", None):
            self.assertFalse(vision_tool.available())
        with patch("brain.vision_tool.config", self.ready), \
                patch("brain.vision_tool._TRACKER", _Tracker(b"\xff\xd8")):
            self.assertTrue(vision_tool.available())

    async def test_missing_frame_or_key_degrades_without_http(self):
        sent = []
        with patch("brain.vision_tool.config", replace(self.ready, vlm_api_key="")), \
                patch("brain.vision_tool._TRACKER", _Tracker(b"\xff\xd8")), \
                patch("brain.vision_tool.httpx.AsyncClient") as client:
            self.assertEqual(await vision_tool.look("这是什么"), vision_tool.UNAVAILABLE)
        with patch("brain.vision_tool.config", self.ready), \
                patch("brain.vision_tool._TRACKER", _Tracker(None)), \
                patch("brain.vision_tool.httpx.AsyncClient") as client:
            self.assertEqual(await vision_tool.look("这是什么"), vision_tool.UNAVAILABLE)
        client.assert_not_called()
        self.assertEqual(sent, [])

    async def test_endpoint_building_accepts_v1_or_root(self):
        with patch("brain.vision_tool.config", replace(self.ready, vlm_base_url="http://127.0.0.1:8081")):
            self.assertEqual(vision_tool.endpoint(), "http://127.0.0.1:8081/chat/completions")
        with patch("brain.vision_tool.config", replace(self.ready, vlm_base_url="http://127.0.0.1:8081/v1/")):
            self.assertEqual(vision_tool.endpoint(), "http://127.0.0.1:8081/v1/chat/completions")

    async def test_unavailable_reason_is_logged(self):
        cases = ((replace(self.ready, vlm_enabled=False), "VLM_ENABLED=0"),
                 (replace(self.ready, vlm_api_key=""), "VLM_API_KEY"),
                 (replace(self.ready, vlm_base_url=""), "VLM_BASE_URL"))
        for settings, needle in cases:
            with self.subTest(needle=needle), patch("brain.vision_tool.config", settings), \
                    patch("brain.vision_tool._TRACKER", _Tracker(b"\xff\xd8")):
                buffer = io.StringIO()
                with contextlib.redirect_stdout(buffer):
                    result = await vision_tool.look("看看")
                self.assertEqual(result, vision_tool.UNAVAILABLE)
                self.assertIn("[VLM]", buffer.getvalue())
                self.assertIn(needle, buffer.getvalue())

    async def test_auto_discovers_loaded_model_when_unset(self):
        requests = []

        def handler(request):
            requests.append(str(request.url))
            if request.url.path.endswith("/models"):
                return httpx.Response(200, json={"data": [
                    {"id": "other-model", "loaded": False},
                    {"id": "local-vlm-4bit", "loaded": True},
                ]})
            body = json.loads(request.content)
            assert body["model"] == "local-vlm-4bit"
            return httpx.Response(200, json={"choices": [{"message": {"content": "蓝色桌面。"}}]})

        transport = httpx.MockTransport(handler)
        real_client = httpx.AsyncClient
        with patch("brain.vision_tool.config", replace(self.ready, vlm_model="",
                                                       vlm_base_url="http://127.0.0.1:8081")), \
                patch("brain.vision_tool._TRACKER", _Tracker(b"\xff\xd8")), \
                patch("brain.vision_tool.httpx.AsyncClient",
                      lambda **_: real_client(transport=transport)), \
                contextlib.redirect_stdout(io.StringIO()):
            text = await vision_tool.look("这是哪")
        self.assertEqual(text, "蓝色桌面。")
        self.assertEqual(requests[0], "http://127.0.0.1:8081/v1/models")
        self.assertEqual(requests[1], "http://127.0.0.1:8081/chat/completions")

    async def test_non_200_logs_status_and_model_hint(self):
        def handler(_request):
            return httpx.Response(400, json={"error": "model not found: qwen-vl-plus"})

        transport = httpx.MockTransport(handler)
        real_client = httpx.AsyncClient
        buffer = io.StringIO()
        with patch("brain.vision_tool.config", self.ready), \
                patch("brain.vision_tool._TRACKER", _Tracker(b"\xff\xd8")), \
                patch("brain.vision_tool.httpx.AsyncClient",
                      lambda **_: real_client(transport=transport)), \
                contextlib.redirect_stdout(buffer):
            text = await vision_tool.look("看看")
        self.assertEqual(text, vision_tool.UNAVAILABLE)
        out = buffer.getvalue()
        self.assertIn("HTTP 400", out)
        self.assertIn("model not found", out)
        self.assertIn("/v1/models", out)
        self.assertNotIn("base64", out)

    async def test_client_bypasses_proxy_env(self):
        seen = {}

        def handler(_request):
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

        transport = httpx.MockTransport(handler)
        real_client = httpx.AsyncClient

        def factory(**kwargs):
            seen.update(kwargs)
            return real_client(transport=transport, **{k: v for k, v in kwargs.items() if k != "trust_env"})

        with patch("brain.vision_tool.config", self.ready), \
                patch("brain.vision_tool._TRACKER", _Tracker(b"\xff\xd8")), \
                patch("brain.vision_tool.httpx.AsyncClient", factory), \
                contextlib.redirect_stdout(io.StringIO()):
            await vision_tool.look("看看")
        self.assertIs(seen.get("trust_env"), False)

    async def test_success_posts_single_jpeg_and_returns_text(self):
        requests = []

        def handler(request):
            body = json.loads(request.content)
            requests.append((str(request.url), body))
            return httpx.Response(200, json={"choices": [{"message": {"content": " 桌上有一个马克杯。 "}}]})

        transport = httpx.MockTransport(handler)
        real_client = httpx.AsyncClient
        with patch("brain.vision_tool.config", self.ready), \
                patch("brain.vision_tool._TRACKER", _Tracker(b"\xff\xd8\xff\xd9")), \
                patch("brain.vision_tool.httpx.AsyncClient",
                      lambda **_: real_client(transport=transport)), \
                patch("brain.vision_tool.data_url", lambda _b: "data:image/jpeg;base64,QUJD"):
            text = await vision_tool.look("桌上有什么")
        self.assertEqual(text, "桌上有一个马克杯。")
        url, body = requests[0]
        self.assertEqual(url, "https://vlm.example/v1/chat/completions")
        content = body["messages"][0]["content"]
        self.assertEqual(content[0]["text"], "桌上有什么")
        self.assertEqual(content[1]["image_url"]["url"], "data:image/jpeg;base64,QUJD")
        self.assertEqual(body["model"], "qwen-vl-plus")

    async def test_http_error_and_timeout_degrade(self):
        for exc in (httpx.ConnectError("offline"), TimeoutError("slow")):
            with self.subTest(exc=type(exc).__name__), \
                    patch("brain.vision_tool.config", self.ready), \
                    patch("brain.vision_tool._TRACKER", _Tracker(b"\xff\xd8")):
                class Client:
                    async def __aenter__(self):
                        return self

                    async def __aexit__(self, *_a):
                        return False

                    async def post(self, *_a, _exc=exc, **_k):
                        raise _exc

                with patch("brain.vision_tool.httpx.AsyncClient", lambda **_: Client()):
                    self.assertEqual(await vision_tool.look("看看"), vision_tool.UNAVAILABLE)


if __name__ == "__main__":
    unittest.main()
