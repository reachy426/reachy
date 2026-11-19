"""中英都走 Serena，且 make_tts 固定返回 Qwen3TTS。不加载模型。"""
import unittest
from unittest import mock

from brain.qwen3_tts import SPEAKER, _budget, _split_segments
from brain.tts import make_tts


class SerenaVoiceTest(unittest.TestCase):
    def test_zh_and_en_share_serena(self):
        segs = _split_segments("你好 Hello あ")
        self.assertEqual([lang for lang, _ in segs], ["zh", "en"])
        self.assertEqual(SPEAKER, "Serena")
        self.assertLess(_budget("Hello"), 30)

    def test_make_tts_returns_qwen3(self):
        with mock.patch("brain.qwen3_tts.Qwen3TTS", autospec=True) as m:
            self.assertIs(make_tts(), m.return_value)


if __name__ == "__main__":
    unittest.main()
