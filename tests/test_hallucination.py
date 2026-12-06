"""字幕幻觉过滤：不加载 Whisper / 不连 MLX。"""
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

from brain.hallucination import is_echo, norm_text, strip_hallucinations
from brain.llm import MLXChat
from brain.stt_whisper import ALLOWED_LANGUAGES, STT, _join_segments

_PHRASE = "这个主意真棒，索兰娅眼光好，字幕这么棒你绝对会开心？"


class HallucinationTest(unittest.IsolatedAsyncioTestCase):
    def test_known_phrase_dropped(self):
        self.assertEqual(strip_hallucinations(_PHRASE), "")
        self.assertEqual(strip_hallucinations("Ready to chat! 今天天气不错。"), "今天天气不错。")

    def test_subtitle_dash_and_punctuation_only_dropped(self):
        self.assertEqual(strip_hallucinations("- 。"), "")
        self.assertEqual(strip_hallucinations(" - "), "")
        self.assertEqual(strip_hallucinations("- 你好。"), "你好。")
        self.assertEqual(strip_hallucinations("……"), "")

    def test_yoyo_credit_dropped(self):
        self.assertEqual(strip_hallucinations("优优独播剧场——YoYo Television Series Exclusive"), "")
        self.assertEqual(strip_hallucinations("你好。优优独播剧场——YoYo Television。"), "你好。")
        self.assertEqual(strip_hallucinations("YoYo Television Series Exclusive"), "")

    def test_real_speech_kept(self):
        text = "你好。今天天气不错。"
        self.assertEqual(strip_hallucinations(text), text)
        mixed = "你好。这个主意真棒。索兰娅眼光好。"
        self.assertEqual(strip_hallucinations(mixed), "你好。")

    def test_join_keeps_quiet_speech_and_drops_credits(self):
        segs = [
            SimpleNamespace(text="你好", avg_logprob=-1.4, compression_ratio=1.1),
            SimpleNamespace(text="字幕by索兰娅", avg_logprob=-0.2, compression_ratio=1.2),
            SimpleNamespace(text="哈哈" * 20, avg_logprob=-0.2, compression_ratio=3.0),
        ]
        self.assertEqual(_join_segments(segs), "你好")

    def test_stt_whitelist_excludes_ja(self):
        self.assertNotIn("ja", ALLOWED_LANGUAGES)

    async def test_stt_drops_confident_nonwhitelist(self):
        stt = object.__new__(STT)  # 不加载 Whisper，只验语言分流

        async def fake_transcribe(x, language):
            self.assertIsNone(language)
            return ("こんにちは", SimpleNamespace(language="ja", language_probability=0.9))

        stt._transcribe = fake_transcribe
        self.assertEqual(await stt.transcribe(np.zeros(3200, dtype=np.float32)), "")

    async def test_llm_does_not_speak_or_remember_phrase(self):
        chat = MLXChat()

        async def fake_create(**kwargs):
            async def gen():
                for piece in ("这个主意真棒。", "索兰娅眼光好。"):
                    delta = mock.Mock(content=piece)
                    yield mock.Mock(choices=[mock.Mock(delta=delta)])
            return gen()

        chat._client.chat.completions.create = fake_create
        spoken = [seg async for seg in chat.stream_sentences("你好")]
        self.assertEqual(spoken, [])
        self.assertEqual([m["role"] for m in chat._messages], ["system"])

    async def test_llm_keeps_normal_reply(self):
        chat = MLXChat()

        async def fake_create(**kwargs):
            async def gen():
                for piece in ("你好呀。", "很高兴见到你。"):
                    delta = mock.Mock(content=piece)
                    yield mock.Mock(choices=[mock.Mock(delta=delta)])
            return gen()

        chat._client.chat.completions.create = fake_create
        spoken = [seg async for seg in chat.stream_sentences("你好")]
        self.assertEqual(spoken, ["你好呀。很高兴见到你。"])
        self.assertEqual(chat._messages[-1]["content"], "你好呀。很高兴见到你。")

    async def test_llm_does_not_repeat_last_reply(self):
        chat = MLXChat()
        chat._messages.append({"role": "assistant", "content": "我已经说过这句话呀。"})

        async def fake_create(**kwargs):
            sent = kwargs["messages"][-1]["content"]
            self.assertEqual(sent, "继续")
            self.assertIn("不要复述", kwargs["messages"][0]["content"])

            async def gen():
                delta = mock.Mock(content="我已经说过这句话呀。")
                yield mock.Mock(choices=[mock.Mock(delta=delta)])
            return gen()

        chat._client.chat.completions.create = fake_create
        spoken = [seg async for seg in chat.stream_sentences("继续")]
        self.assertEqual(spoken, [])
        self.assertEqual([m["role"] for m in chat._messages], ["system", "assistant"])

    async def test_llm_streams_more_than_three_sentences(self):
        chat = MLXChat()
        sents = [f"这是测试第{i}句。" for i in range(5)]

        async def fake_create(**kwargs):
            self.assertEqual(kwargs["max_tokens"], 512)

            async def gen():
                for s in sents:
                    yield mock.Mock(choices=[mock.Mock(delta=mock.Mock(content=s))])
            return gen()

        chat._client.chat.completions.create = fake_create
        spoken = [seg async for seg in chat.stream_sentences("讲长一点")]
        self.assertEqual(spoken, sents)

    def test_echo_dedup(self):
        self.assertTrue(is_echo("今天天气不错", norm_text("今天天气不错。")))
        self.assertTrue(is_echo("今天天气不错。", norm_text("今天天气不错")))
        self.assertFalse(is_echo("继续", norm_text("今天天气不错。")))
        self.assertFalse(is_echo("你好", norm_text("")))

    def test_outbound_keeps_system_prompt_static(self):
        chat = MLXChat()
        initial = chat._outbound()[0]
        chat._messages.append({"role": "user", "content": "现在几点"})
        self.assertEqual(chat._outbound()[0], initial)
        self.assertNotIn("本地时间", chat._outbound()[0]["content"])


if __name__ == "__main__":
    unittest.main()
