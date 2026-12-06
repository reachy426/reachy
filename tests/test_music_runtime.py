"""听歌模式的运行时行为：有声续期、静音超时、本地直通开启。"""
import asyncio
import contextlib
import io
import unittest
from unittest.mock import patch

from test_presence import _FrameDuplex, _HeadVAD, _TextSTT
from test_sim import FakeMini

import main
from brain.music import MusicMode
from motion.audio_dsp import AudioDsp, Features


class _FakeDsp(AudioDsp):
    """按给定电平产生特征，paused=低于绝对静音底线。"""

    def __init__(self, level):
        super().__init__()
        self.level = level

    def snapshot(self):
        paused = self.level < 0.004
        return Features(1, self.level, 0.0, 1.0, paused)


class SoundKeepsModeAliveTest(unittest.IsolatedAsyncioTestCase):
    async def _run(self, mode, rms, seconds):
        fsm = main.ReachyFSM(FakeMini())
        fsm.mic_rms = rms
        fsm.dsp = _FakeDsp(rms)
        stop = asyncio.Event()
        buffer = io.StringIO()
        with patch("brain.motion_loop.music", mode), contextlib.redirect_stdout(buffer):
            task = asyncio.create_task(fsm.motion_loop(stop, None))
            await asyncio.sleep(seconds)
            task_frames = fsm.mic_rms  # 保持引用，避免优化掉
            stop.set()
            await asyncio.wait_for(task, 2)
        return buffer.getvalue(), task_frames

    async def test_sound_without_bpm_keeps_mode_then_silence_exits(self):
        mode = MusicMode(idle_exit_sec=1.0)
        mode.enter()
        with patch("brain.motion_loop.music", mode):
            out, _ = await self._run(mode, 0.05, 1.4)   # 一直有声音，未锁拍
        self.assertTrue(mode.enabled)
        self.assertNotIn("退出听歌模式", out)
        with patch("brain.motion_loop.music", mode):
            out, _ = await self._run(mode, 0.0, 1.4)    # 持续安静 → 超时退出
        self.assertFalse(mode.enabled)
        self.assertIn("音乐停止", out)


class PauseFadeTest(unittest.IsolatedAsyncioTestCase):
    async def test_two_second_silence_fades_without_exit(self):
        mode = MusicMode(idle_exit_sec=20)
        mode.enter()
        fsm = main.ReachyFSM(FakeMini())
        fsm.dsp = _FakeDsp(0.05)
        stop = asyncio.Event()
        with patch("brain.motion_loop.music", mode), contextlib.redirect_stdout(io.StringIO()):
            task = asyncio.create_task(fsm.motion_loop(stop, None))
            await asyncio.sleep(0.3)
            fsm.dsp = _FakeDsp(0.0)          # 音乐暂停：静音 2s
            await asyncio.sleep(2.0)
            self.assertTrue(mode.enabled)    # 暂停 ≠ 退出
            fsm.dsp = _FakeDsp(0.05)         # 复声立刻恢复
            await asyncio.sleep(0.3)
            self.assertTrue(mode.enabled)
            stop.set()
            await asyncio.wait_for(task, 3)
        self.assertTrue(mode.enabled)

    async def test_idle_timeout_exits_only_after_full_window(self):
        mode = MusicMode(idle_exit_sec=1.0)
        mode.enter()
        fsm = main.ReachyFSM(FakeMini())
        fsm.dsp = _FakeDsp(0.0)
        stop = asyncio.Event()
        buffer = io.StringIO()
        with patch("brain.motion_loop.music", mode), contextlib.redirect_stdout(buffer):
            task = asyncio.create_task(fsm.motion_loop(stop, None))
            await asyncio.sleep(1.4)
            stop.set()
            await asyncio.wait_for(task, 3)
        self.assertFalse(mode.enabled)
        self.assertIn("音乐停止", buffer.getvalue())


class LocalDirectEnterTest(unittest.IsolatedAsyncioTestCase):
    async def test_local_phrase_enters_music_mode_without_tool(self):

        mode = MusicMode()
        mode.exit("重置")
        fsm = main.ReachyFSM(FakeMini())
        frames = [__import__("numpy").full(480, 0.05, dtype="float32")] * 30
        stop = asyncio.Event()
        buffer = io.StringIO()
        with patch("brain.runtime.music", mode), contextlib.redirect_stdout(buffer):
            task = asyncio.create_task(fsm.listen_loop(
                _FrameDuplex(frames), _HeadVAD(), _HeadVAD(), _TextSTT("进入听歌模式"), stop))
            await asyncio.sleep(0.05)
            stop.set()
            await asyncio.wait_for(task, 2)
        self.assertTrue(mode.enabled)
        self.assertEqual(fsm.transcripts.qsize(), 0)  # 不当成对话内容
        self.assertIn("[MUSIC] 本地直通：进入听歌模式", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
