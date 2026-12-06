"""打盹边界与噪声/有效文本的唤醒门控（纯离线）。"""
import asyncio
import unittest

import numpy as np
from test_sim import FakeMini

import main
from motion.affect import Affect


class _FrameDuplex:
    is_playing = False

    def __init__(self, frames):
        self.frames = list(frames)

    async def read(self, timeout=None):
        await asyncio.sleep(0)
        return self.frames.pop(0) if self.frames else None

    def clear_spk(self):
        pass

    def drain(self):
        pass


class _HeadVAD:
    """前 5 帧有人声（凑够 START_FRAMES），之后静音。"""

    def __init__(self):
        self.seen = 0

    def reset(self):
        pass

    def is_speech(self, frame):
        self.seen += 1
        return self.seen <= 5


class _TextSTT:
    def __init__(self, text):
        self.text = text

    async def transcribe(self, audio):
        return self.text


class PresenceTest(unittest.IsolatedAsyncioTestCase):
    async def test_noise_keeps_dozing_but_valid_text_wakes(self):

        for text, should_wake in (("", False), ("你好", True)):
            with self.subTest(text=text or "空转写"):
                fsm = main.ReachyFSM(FakeMini())
                fsm.affect = Affect(doze_after=60)
                fsm.affect.update(120)
                self.assertTrue(fsm.affect.dozing)
                frames = [np.full(480, 0.05, dtype=np.float32)] * 30
                stop = asyncio.Event()
                task = asyncio.create_task(fsm.listen_loop(
                    _FrameDuplex(frames), _HeadVAD(), _HeadVAD(), _TextSTT(text), stop))
                await asyncio.sleep(0.05)
                stop.set()
                await asyncio.wait_for(task, 2)
                self.assertEqual(fsm.affect.dozing, not should_wake)
                self.assertEqual(fsm.transcripts.qsize(), 1 if should_wake else 0)


if __name__ == "__main__":
    unittest.main()
