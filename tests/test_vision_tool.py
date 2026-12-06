"""see_camera：按需单帧、缩放编码、缺 Key 降级、VLM 失败不崩。"""
import json
import unittest
from dataclasses import replace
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


class VisionToolTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.ready = replace(config, vlm_enabled=True, vlm_api_key="test-key",
                             vlm_model="qwen-vl-plus", vlm_base_url="https://vlm.example/v1")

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
