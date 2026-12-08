"""中英沿用所选音色，make_tts 固定返回 Qwen3TTS。不加载模型。"""
import asyncio
import os
import subprocess
import sys
import types
import unittest
from dataclasses import replace
from unittest import mock

from brain.qwen3_tts import Qwen3TTS
from brain.tts import make_tts
from brain.tts_voice import (
    budget,
    clone_options,
    clone_ref,
    release_cache,
    synthesis_options,
)
from config import _choice, _float, _tts_model_dir, config


class SerenaVoiceTest(unittest.IsolatedAsyncioTestCase):
    def test_whole_segment_language_and_sampling(self):
        for text, language, temperature in (("你好", "Chinese", 0.55), ("Hello", "English", 0.5),
                                             ("我用 Python 写代码", "Chinese", 0.55)):
            with self.subTest(text=text):
                opts = synthesis_options(text)
                self.assertEqual((opts["text"], opts["speaker"], opts["language"]), (text, "Serena", language))
                self.assertEqual((opts["temperature"], opts["top_p"], opts["repetition_penalty"]),
                                 (temperature, 0.85, 1.15))
        with mock.patch("brain.tts_voice.config", replace(config, tts_mixed_language="Chinese",
                                                         tts_zh_temperature=0.4)):
            opts = synthesis_options("我用 Python 写代码")
        self.assertEqual((opts["language"], opts["temperature"]), ("Chinese", 0.4))
        self.assertLess(budget("Hello"), 30)

    def test_selected_speaker_applies_to_both_languages(self):
        with mock.patch("brain.tts_voice.config", replace(config, tts_speaker="Vivian")):
            for text in ("你好", "Hello", "你好 Python"):
                self.assertEqual(synthesis_options(text)["speaker"], "Vivian")

    def test_mixed_defaults_to_explicit_chinese_not_auto(self):
        self.assertEqual(config.tts_mixed_language, "Chinese")  # 显式语言，避免 auto 漂移

    async def test_mixed_text_is_one_worker_request(self):
        tts = Qwen3TTS.__new__(Qwen3TTS)
        tts._reader = asyncio.current_task()
        tts._lock, tts._seq, tts._q = asyncio.Lock(), 0, asyncio.Queue()
        tts._q.put_nowait((1, None, None))
        with mock.patch.object(tts, "_send") as send:
            self.assertEqual([chunk async for chunk in tts.stream("我用 Python 写代码")], [])
        sent = [c.args[0] for c in send.call_args_list]
        self.assertEqual([m for m in sent if m["type"] == "synth"],
                         [{"type": "synth", "turn_id": 1, "text": "我用 Python 写代码"}])
        self.assertEqual([m["type"] for m in sent if m["type"] != "synth"], ["cancel", "idle"])

    def test_import_does_not_disable_hf_downloads_in_parent(self):
        env = dict(os.environ)
        env.pop("HF_HUB_OFFLINE", None)
        cmd = "import os; import brain.qwen3_tts; assert 'HF_HUB_OFFLINE' not in os.environ"
        subprocess.run([sys.executable, "-c", cmd], env=env, check=True, timeout=5)

    def test_make_tts_returns_qwen3(self):
        with mock.patch("brain.qwen3_tts.Qwen3TTS", autospec=True) as m:
            self.assertIs(make_tts(), m.return_value)


class VoiceModeTest(unittest.TestCase):
    def test_choice_and_model_size_map_to_dirs(self):
        with mock.patch.dict(os.environ, {"TTS_VOICE_MODE": "clone"}):
            self.assertEqual(_choice("TTS_VOICE_MODE", "preset", {"preset", "clone"}), "clone")
        with mock.patch.dict(os.environ, {"TTS_VOICE_MODE": "bogus"}):
            self.assertEqual(_choice("TTS_VOICE_MODE", "preset", {"preset", "clone"}), "preset")
        with mock.patch.dict(os.environ, {"TTS_MODEL_SIZE": "1.7b"}):
            self.assertTrue(_tts_model_dir().endswith("Qwen3-TTS-12Hz-1.7B-CustomVoice-8bit"))
        with mock.patch.dict(os.environ, {"TTS_MODEL_SIZE": ""}):
            self.assertTrue(_tts_model_dir().endswith("Qwen3-TTS-12Hz-0.6B-CustomVoice-8bit"))
        with mock.patch.dict(os.environ, {"VAD_MAX_SPEECH_SEC": "15"}):
            self.assertEqual(_float("VAD_MAX_SPEECH_SEC", 15.0), 15.0)
        with mock.patch.dict(os.environ, {"VAD_MAX_SPEECH_SEC": ""}):
            self.assertEqual(_float("VAD_MAX_SPEECH_SEC", 15.0), 15.0)

    def test_clone_guards_and_base_api(self):
        with mock.patch("brain.tts_voice.config", replace(config, tts_ref_audio="", tts_ref_text="")), \
                self.assertRaisesRegex(RuntimeError, "TTS_REF_AUDIO"):
            clone_ref(object())
        with mock.patch("brain.tts_voice.config", replace(config, tts_ref_audio="a.wav", tts_ref_text="你好")), \
                self.assertRaisesRegex(RuntimeError, "Base"):
            clone_ref(mock.Mock(speaker_encoder=None))

        opts = clone_options("你好", "REF", "参考音频文字")
        self.assertEqual((opts["text"], opts["ref_audio"], opts["ref_text"], opts["lang_code"]),
                         ("你好", "REF", "参考音频文字", "Chinese"))
        self.assertNotIn("speaker", opts)
        self.assertNotIn("language", opts)
        self.assertTrue(opts["stream"])

    def test_release_cache_guarded_and_idle_only(self):
        release_cache(False)  # 非空闲不触发任何导入
        fake = mock.Mock()
        mlx = types.ModuleType("mlx")
        mlx.core = fake  # ty: ignore[missing-attribute]
        with mock.patch.dict(sys.modules, {"mlx": mlx, "mlx.core": fake}):
            release_cache(True)
        fake.clear_cache.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
