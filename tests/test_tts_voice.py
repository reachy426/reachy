"""中英都走 Serena，且不因参考音频自动换声。不加载模型。"""
import os
import unittest
from unittest import mock

from brain.qwen3_tts import _SPEAKERS, _budget, _resolve_ref, _split_segments
from brain.tts import DEFAULT_ENGINE


class SerenaVoiceTest(unittest.TestCase):
    def test_zh_and_en_share_serena(self):
        segs = _split_segments("你好 Hello あ")
        self.assertEqual([lang for lang, _ in segs], ["zh", "en"])
        self.assertEqual(_SPEAKERS["zh"], "Serena")
        self.assertEqual(_SPEAKERS["en"], "Serena")
        self.assertLess(_budget("Hello"), 30)

    def test_ref_wav_does_not_override(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TTS_REF_AUDIO", None)
            self.assertIsNone(_resolve_ref(None))
            self.assertEqual(_resolve_ref("assets/ref.wav"), "assets/ref.wav")

    def test_default_engine_is_qwen3(self):
        self.assertEqual(DEFAULT_ENGINE, "qwen3")

    def test_kokoro_split_drops_kana(self):
        from brain import tts as tts_mod
        self.assertEqual([lang for lang, _ in tts_mod._split_segments("你好 Hello あ")], ["zh", "en"])
        self.assertNotIn("ja", tts_mod._VOICES)


if __name__ == "__main__":
    unittest.main()
