"""中英都走 Vivian，且不因参考音频自动换声。不加载模型。"""
import os
import unittest
from unittest import mock

from brain.qwen3_tts import SPEAKER, _VOICES, _resolve_ref, _split_segments
from brain.tts import DEFAULT_ENGINE


class VivianVoiceTest(unittest.TestCase):
    def test_zh_and_en_share_vivian(self):
        segs = _split_segments("你好 Hello")
        langs = [lang for lang, _ in segs]
        self.assertEqual(langs, ["zh", "en"])
        self.assertTrue(all(_VOICES[lang] == SPEAKER == "Vivian" for lang, _ in segs))

    def test_ref_wav_does_not_override(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TTS_REF_AUDIO", None)
            self.assertIsNone(_resolve_ref(None))
            self.assertEqual(_resolve_ref("assets/ref.wav"), "assets/ref.wav")

    def test_default_engine_is_qwen3(self):
        self.assertEqual(DEFAULT_ENGINE, "qwen3")


if __name__ == "__main__":
    unittest.main()
