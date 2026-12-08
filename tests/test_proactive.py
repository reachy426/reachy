"""主动欢迎：离开时长、人脸稳定、空闲态与冷却四道门。"""
import asyncio
import unittest
from types import SimpleNamespace

import numpy as np

from brain.motion_loop import _speak_canned
from brain.proactive import GREETING, Greeter
from brain.runtime import ReachyFSM


class GreeterTest(unittest.TestCase):
    def test_requires_long_absence_before_greeting(self):
        greeter = Greeter(away_sec=600, cooldown_sec=1800)
        self.assertIsNone(greeter.update(0.0, True, True))       # 一直在
        self.assertIsNone(greeter.update(10.0, False, True))     # 离开
        self.assertIsNone(greeter.update(20.0, True, True))      # 20s 就回来，太短
        self.assertIsNone(greeter.update(30.0, False, True))
        self.assertIsNone(greeter.update(700.0, True, True))     # 离开 670s
        self.assertIsNone(greeter.update(700.5, True, True))     # 未稳定
        self.assertEqual(greeter.update(702.0, True, True), GREETING)

    def test_busy_state_blocks_then_idle_greets(self):
        greeter = Greeter(away_sec=10, cooldown_sec=1000, stable_sec=0.5)
        greeter.update(0.0, False, True)
        greeter.update(11.0, True, True)                      # 回来
        self.assertIsNone(greeter.update(11.1, True, False))  # SPEAKING/THINKING
        self.assertEqual(greeter.update(11.8, True, True), GREETING)

    def test_cooldown_blocks_repeat_greeting(self):
        greeter = Greeter(away_sec=10, cooldown_sec=1000, stable_sec=0.5)
        greeter.update(0.0, False, True)
        greeter.update(20.0, True, True)
        self.assertEqual(greeter.update(20.6, True, True), GREETING)
        greeter.update(30.0, False, True)     # 再次离开
        greeter.update(60.0, True, True)      # 离开 30s，足够久
        self.assertIsNone(greeter.update(61.0, True, True))  # 仍在冷却内

    def test_disabled_never_greets(self):
        greeter = Greeter(enabled=False, away_sec=10, cooldown_sec=10)
        greeter.update(0.0, False, True)
        self.assertIsNone(greeter.update(500.0, True, True))


class CannedGreetTest(unittest.IsolatedAsyncioTestCase):
    async def test_greeting_plays_through_tts_without_llm(self):
        class TTS:
            async def stream(self, text):
                self.text = text
                yield np.ones(2, dtype=np.float32)
                yield np.full(2, 2, dtype=np.float32)

        class Duplex:
            def __init__(self):
                self.written, self.finished = [], False

            async def write(self, chunk):
                self.written.extend(chunk.tolist())

            async def write_boundary(self, done):
                self.finished = True
                done()

        tts, duplex = TTS(), Duplex()
        fsm = ReachyFSM(None)
        fsm._tts, fsm._duplex = tts, duplex
        await _speak_canned(fsm, GREETING, asyncio.Event())
        self.assertEqual(tts.text, GREETING)
        self.assertEqual(duplex.written, [1, 1, 2, 2])
        self.assertTrue(duplex.finished)

    async def test_missing_tts_is_a_noop(self):
        await _speak_canned(SimpleNamespace(_tts=None, _duplex=None), GREETING, asyncio.Event())


if __name__ == "__main__":
    unittest.main()
