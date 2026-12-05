"""中英都走 Serena，且 make_tts 固定返回 Qwen3TTS。不加载模型。"""
import asyncio
import os
import subprocess
import sys
import unittest
from dataclasses import replace
from unittest import mock

from brain.qwen3_tts import Qwen3TTS, _budget, _synthesis_options
from brain.tts import make_tts
from config import config


class SerenaVoiceTest(unittest.IsolatedAsyncioTestCase):
    def test_whole_segment_language_and_sampling(self):
        for text, language, temperature in (("你好", "Chinese", 0.55), ("Hello", "English", 0.5),
                                             ("我用 Python 写代码", "Auto", 0.55)):
            with self.subTest(text=text):
                opts = _synthesis_options(text)
                self.assertEqual((opts["text"], opts["speaker"], opts["language"]), (text, "Serena", language))
                self.assertEqual((opts["temperature"], opts["top_p"], opts["repetition_penalty"]),
                                 (temperature, 0.85, 1.15))
        with mock.patch("brain.qwen3_tts.config", replace(config, tts_mixed_language="Chinese",
                                                         tts_zh_temperature=0.4)):
            opts = _synthesis_options("我用 Python 写代码")
        self.assertEqual((opts["language"], opts["temperature"]), ("Chinese", 0.4))
        self.assertLess(_budget("Hello"), 30)

    async def test_mixed_text_is_one_worker_request(self):
        tts = Qwen3TTS.__new__(Qwen3TTS)
        tts._reader = asyncio.current_task()
        tts._lock, tts._seq, tts._q = asyncio.Lock(), 0, asyncio.Queue()
        tts._q.put_nowait((1, None, None))
        with mock.patch.object(tts, "_send") as send:
            self.assertEqual([chunk async for chunk in tts.stream("我用 Python 写代码")], [])
        self.assertEqual([c.args[0] for c in send.call_args_list if c.args[0]["type"] == "synth"],
                         [{"type": "synth", "turn_id": 1, "text": "我用 Python 写代码"}])

    def test_import_does_not_disable_hf_downloads_in_parent(self):
        env = dict(os.environ)
        env.pop("HF_HUB_OFFLINE", None)
        cmd = "import os; import brain.qwen3_tts; assert 'HF_HUB_OFFLINE' not in os.environ"
        subprocess.run([sys.executable, "-c", cmd], env=env, check=True, timeout=5)

    def test_make_tts_returns_qwen3(self):
        with mock.patch("brain.qwen3_tts.Qwen3TTS", autospec=True) as m:
            self.assertIs(make_tts(), m.return_value)


if __name__ == "__main__":
    unittest.main()
