"""本地文本兜底：LOCAL_LLM_* 别名与 /v1/models 自动探测（适配 8081 单进程）。"""
import contextlib
import io
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from brain.chat_api import LocalClient, make_chat
from config import _env, config


class LocalDiscoveryTest(unittest.TestCase):
    def test_env_aliases(self):
        with patch.dict("os.environ", {"LOCAL_LLM_BASE_URL": "http://127.0.0.1:8081/v1",
                                       "LOCAL_LLM_MODEL": ""}, clear=True):
            self.assertEqual(_env("LOCAL_LLM_BASE_URL", "x"), "http://127.0.0.1:8081/v1")
            self.assertEqual(_env("LOCAL_LLM_MODEL", "fallback"), "fallback")

    def test_make_chat_uses_local_aliases(self):
        with patch.dict("os.environ", {"DEEPSEEK_API_KEY": "k"}, clear=True), \
                patch("brain.chat_api.config", replace(config, llm_mode="local",
                                                       local_llm_base_url="http://127.0.0.1:8081/v1",
                                                       local_llm_model="")), \
                contextlib.redirect_stdout(io.StringIO()):
            chat = make_chat()
        self.assertEqual(chat._local.base_url, "http://127.0.0.1:8081/v1")
        self.assertEqual(chat._local.model, "")


class DiscoveryCallTest(unittest.IsolatedAsyncioTestCase):
    async def test_empty_model_discovered_once(self):
        client = LocalClient("http://127.0.0.1:8081/v1", "")
        client.client = Mock()
        client.client.models.list = AsyncMock(
            return_value=SimpleNamespace(data=[SimpleNamespace(id="mlx-community/Qwen2.5-VL-3B")]))
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            first = await client._model()
            second = await client._model()
        self.assertEqual((first, second), ("mlx-community/Qwen2.5-VL-3B",) * 2)
        self.assertEqual(client.client.models.list.await_count, 1)
        self.assertIn("[LOCAL] model=mlx-community/Qwen2.5-VL-3B", buffer.getvalue())

    async def test_discovery_failure_falls_back_to_config(self):
        client = LocalClient("http://127.0.0.1:8081/v1", "")
        client.client = Mock()
        client.client.models.list = AsyncMock(side_effect=RuntimeError("offline"))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(await client._model(), config.llm_model)


if __name__ == "__main__":
    unittest.main()
