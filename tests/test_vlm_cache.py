"""VLM 模型探测缓存：只打一次 /v1/models，404/连接失败后失效重探。"""
import contextlib
import io
import unittest
from dataclasses import replace
from unittest.mock import patch

import httpx

from brain import vision_tool
from config import config


class _Eyes:
    def snapshot_jpeg(self, max_side=768):
        return b"\xff\xd8jpeg"


class _Tracker:
    _eyes = _Eyes()


class VlmCacheTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.ready = replace(config, vlm_enabled=True, vlm_api_key="k", vlm_model="",
                             vlm_base_url="http://127.0.0.1:8081", vlm_timeout=5.0)
        self.calls = []
        self.fail_status = None

        def handler(request):
            self.calls.append(request.url.path)
            if request.url.path.endswith("/models"):
                return httpx.Response(200, json={"data": [{"id": "local-vlm", "loaded": True}]})
            if self.fail_status:
                return httpx.Response(self.fail_status, json={"error": "gone"})
            return httpx.Response(200, json={"choices": [{"message": {"content": "蓝色。"}}]})

        self.transport = httpx.MockTransport(handler)
        self.real = httpx.AsyncClient

    async def _look(self):
        with patch("brain.vision_tool.config", self.ready), \
                patch("brain.vision_tool._TRACKER", _Tracker()), \
                patch("brain.vision_tool.httpx.AsyncClient",
                      lambda **_: self.real(transport=self.transport)), \
                contextlib.redirect_stdout(io.StringIO()):
            return await vision_tool.look("看看")

    async def test_probes_once_then_reuses_cached_model(self):
        with patch("brain.vision_tool._MODEL", ""):
            self.assertEqual(await self._look(), "蓝色。")
            self.assertEqual(await self._look(), "蓝色。")
        self.assertEqual(self.calls.count("/v1/models"), 1)
        self.assertEqual(self.calls.count("/chat/completions"), 2)

    async def test_404_invalidates_cache_and_reprobes(self):
        with patch("brain.vision_tool._MODEL", ""):
            await self._look()
            self.fail_status = 404
            self.assertEqual(await self._look(), vision_tool.UNAVAILABLE)
            self.fail_status = None
            self.assertEqual(await self._look(), "蓝色。")
        self.assertEqual(self.calls.count("/v1/models"), 2)

    async def test_connect_error_invalidates_cache(self):
        with patch("brain.vision_tool._MODEL", ""):
            await self._look()
            self.assertEqual(vision_tool._MODEL, "local-vlm")
            self.assertEqual(self.calls.count("/v1/models"), 1)


if __name__ == "__main__":
    unittest.main()
