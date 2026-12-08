import asyncio
import math
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from brain import tags
from brain.chat import HybridChat
from brain.chat_api import CloudClient, LocalClient
from brain.speak import stream_speak
from motion.talking import GestureOverlay
from robot.audio import DuplexAudio


class SpeechTest(unittest.IsolatedAsyncioTestCase):
    async def test_real_duplex_marks_only_segment_first_output_and_skips_punctuation_tts(self):
        async def segments(_):
            yield "[perk]！"
            yield "[nod]你好。[unapproved]"
            yield "[shake]再见。"
            yield "[tilt]"

        actions, synthesized = [], []

        async def pcm(text):
            synthesized.append(text)
            yield np.zeros(0)
            yield np.full(5, 1.0 if text == "你好。" else 2.0)
            yield np.zeros(3)

        duplex = DuplexAudio(device=0)
        await stream_speak(1, "test", SimpleNamespace(stream_sentences=segments), SimpleNamespace(stream=pcm),
                           duplex, asyncio.Event(), lambda: True, Mock(), Mock(), on_tag=actions.append)
        self.assertEqual(synthesized, ["你好。", "再见。"])
        self.assertEqual(actions, ["perk", "tilt"])
        frame = np.zeros((4, 1), dtype=np.float32)

        async def render_frame():
            duplex._on_audio(np.zeros_like(frame), frame, len(frame), None, None)
            await asyncio.sleep(0)

        await render_frame()
        np.testing.assert_array_equal(frame[:, 0], [1, 1, 1, 1])
        self.assertEqual(actions, ["perk", "tilt", "nod"])
        await render_frame()  # Remainder and another chunk of the same segment.
        self.assertEqual(actions.count("nod"), 1)
        await render_frame()
        np.testing.assert_array_equal(frame[:, 0], [2, 2, 2, 2])
        self.assertEqual(actions, ["perk", "tilt", "nod", "shake"])
        await render_frame()
        self.assertEqual(actions.count("shake"), 1)

    async def test_untagged_short_segments_merge_before_tts(self):
        async def segments(_):
            yield "好。"
            yield "我们开始吧。"

        async def more(_):
            yield "好。"
            yield "[nod]走。"
            yield "再说一句完整的。"

        for stream, expected in ((segments, ["好。我们开始吧。"]),
                                 (more, ["好。走。", "再说一句完整的。"])):
            with self.subTest(expected=expected):
                synthesized = []

                async def pcm(text, _sink=synthesized):
                    _sink.append(text)
                    if False:
                        yield

                await stream_speak(1, "test", SimpleNamespace(stream_sentences=stream),
                                   SimpleNamespace(stream=pcm), DuplexAudio(device=0),
                                   asyncio.Event(), lambda: True, Mock(), Mock())
                self.assertEqual(synthesized, expected)

    async def test_split_tags_and_tag_only_response_do_not_enter_history(self):
        self.assertEqual(tags.split("[outer[nod]x]hi[unknown]! [tilt][per"), ("hi!", "tilt"))
        cloud = Mock(spec=CloudClient)
        local = Mock(spec=LocalClient, model="local")

        async def response(_):
            yield "[no"
            yield "d]第一句有六个字。"
            yield "[perk]"

        cloud.stream.side_effect = response
        with patch.dict("os.environ", {"MOTION_TAGS": "auto"}):
            chat = HybridChat(mode="auto", local=local, cloud=cloud)
        visible = Mock()
        self.assertEqual([s async for s in chat.speech_segments("你好", visible)], ["[nod]第一句有六个字。", "[perk]"])
        visible.assert_called_once()
        self.assertEqual(len(chat._messages), 1)  # Synthesis is not playback.
        chat.note_heard("你好", "第一句有六个字。")
        self.assertEqual(chat._messages[-1]["content"], "第一句有六个字。")

        async def silent(_):
            yield "[perk]"

        cloud.stream.side_effect = silent
        visible.reset_mock()
        self.assertEqual([s async for s in chat.speech_segments("再见", visible)], ["[perk]"])
        visible.assert_not_called()
        local.stream.assert_not_called()

    async def test_thinking_waits_for_first_visible_delta_not_first_sentence(self):
        for early in (True, False):
            with self.subTest(early=early):
                cloud = Mock(spec=CloudClient)
                local = Mock(spec=LocalClient, model="local")
                think = Mock()
                speak = Mock()

                async def reply(_, early=early):
                    yield " [no"
                    yield "d] "
                    if early:
                        yield "字"
                    await asyncio.sleep(0.04)
                    yield "还没分句。"

                async def pcm(_):
                    yield np.ones(4)
                    await asyncio.sleep(0.04)
                    yield np.ones(4)

                cloud.stream.side_effect = reply
                chat = HybridChat(mode="auto", local=local, cloud=cloud)
                with patch("brain.speak.THINK_DELAY", 0.02):
                    await stream_speak(1, "问", chat, SimpleNamespace(stream=pcm), DuplexAudio(device=0),
                                       asyncio.Event(), lambda: True, speak, Mock(), on_thinking=think)
                self.assertEqual(think.call_count, 0 if early else 1)
                speak.assert_called_once()

    async def test_barge_in_or_cancel_closes_waiting_stream_and_timer(self):
        for cancel_task in (True, False):
            with self.subTest(cancel_task=cancel_task):
                running, closed, interrupt = asyncio.Event(), asyncio.Event(), asyncio.Event()
                think = Mock()

                async def segments(_, running=running, closed=closed):
                    yield "[nod]"
                    running.set()
                    try:
                        await asyncio.Future()
                    finally:
                        closed.set()

                turn = stream_speak(1, "问", SimpleNamespace(stream_sentences=segments), None, None,
                                    asyncio.Event(), lambda: True, Mock(), Mock(), on_thinking=think,
                                    interrupt=interrupt)
                with patch("brain.speak.THINK_DELAY", 0.03):
                    task = asyncio.create_task(turn)
                    await asyncio.wait_for(running.wait(), 1)
                    if cancel_task:
                        task.cancel()
                        with self.assertRaises(asyncio.CancelledError):
                            await task
                    else:
                        interrupt.set()
                        await asyncio.wait_for(task, 1)
                    self.assertTrue(closed.is_set())
                    await asyncio.sleep(0.04)
                think.assert_not_called()

    def test_extended_primitive_whitelist(self):
        for name in ("nod", "agree", "shake", "tilt", "curious", "laugh",
                     "surprise", "think", "shy", "perk", "doze"):
            with self.subTest(name=name):
                self.assertEqual(tags.split(f"[{name}]好。"), ("好。", name))
                self.assertEqual(tags.strip(f"[{name}]好。"), "好。")
        for bad in ("angry", "cry", "laugh2"):
            with self.subTest(bad=bad):
                self.assertEqual(tags.split(f"[{bad}]好。"), ("好。", None))

    def test_only_one_primitive_per_segment(self):
        self.assertEqual(tags.split("[nod][shy]你好。"), ("你好。", "shy"))
        self.assertEqual(tags.split("[nod]你好。[shy]"), ("你好。", "shy"))

    def test_latest_action_and_thinking_obey_limits_and_return_to_neutral(self):
        overlay = GestureOverlay()
        overlay.trigger("shake", 0)
        overlay.trigger("thinking", 0)
        yaw, pitch, antenna = overlay.update(0.4, 0.04)
        self.assertEqual(yaw, 0)
        self.assertLess(pitch, 0)
        self.assertGreater(antenna, 0)
        overlay.trigger("shake", 0.4)
        previous = yaw, pitch, antenna
        for tick in range(11, 50):
            go = overlay.update(tick * 0.04, 0.04)
            self.assertLessEqual(abs(go[0]), math.radians(6))
            self.assertLessEqual(abs(go[1]), math.radians(4))
            self.assertTrue(all(abs(a - b) <= math.radians(12) * 0.04 + 1e-10 for a, b in zip(go, previous)))
            previous = go
        self.assertEqual(previous, (0, 0, 0))
