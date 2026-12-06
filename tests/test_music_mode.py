"""听歌模式判决与退出锁：控制/提问不被当歌词，退出后不被元数据拉回。"""
import asyncio
import contextlib
import io
import unittest
from unittest.mock import Mock, patch

import numpy as np
from test_presence import _FrameDuplex, _HeadVAD, _TextSTT
from test_sim import FakeMini

import main
import music.director as director_module
from brain.music import MusicMode
from music.director import Director
from music.metadata import Playback


def _play(playing=True, track_id="t1"):
    return Playback("Song", "Artist", "Album", playing, track_id=track_id)


class ClassifyTest(unittest.TestCase):
    def setUp(self):
        self.mode = MusicMode()

    def test_lyrics_control_and_questions(self):
        cases = {
            "我要飞得更高": "lyrics",
            "暂停": "exit",
            "下一首": "exit",
            "声音大一点": "exit",
            "现在几点了？": "exit",
            "聊聊天吧": "exit",
            "小瑞": "exit",
            "停止音乐": "stop",
            "别放了": "stop",
            "关掉音乐": "stop",
            "换个动作": "switch",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(self.mode.classify(text), expected)

    def test_exit_by_user_locks_director(self):
        probe = Director()
        with patch.object(director_module, "director", probe), \
                contextlib.redirect_stdout(io.StringIO()):
            self.mode.enabled = True
            self.mode.exit_by_user("测试")
        self.assertFalse(self.mode.enabled)
        self.assertTrue(probe.blocked)
        with contextlib.redirect_stdout(io.StringIO()):
            probe.tick(_play(), None, 1.0)
            probe.tick(_play(track_id="t2"), None, 2.0)
        self.assertTrue(probe._user_stopped)  # 换歌也不回拉

    def test_director_unlock_paths(self):
        probe = Director()
        with contextlib.redirect_stdout(io.StringIO()):
            probe.user_stop()
            probe.tick(_play(playing=False), None, 1.0)  # 停止 → 解锁
            decision = probe.tick(_play(), None, 2.0)     # 重新播放 → 可进入
        self.assertTrue(decision.music_mode)


class RuntimeGateTest(unittest.IsolatedAsyncioTestCase):
    async def _listen(self, text, mode):
        fsm = main.ReachyFSM(FakeMini())
        frames = [np.full(480, 0.05, dtype=np.float32)] * 30
        stop = asyncio.Event()
        buffer = io.StringIO()
        with patch("brain.runtime.music", mode), \
                patch("brain.runtime.duck.duck_on_speech") as duck, \
                patch("brain.runtime.player_control.pause_playback") as pause, \
                contextlib.redirect_stdout(buffer):
            task = asyncio.create_task(fsm.listen_loop(
                _FrameDuplex(frames), _HeadVAD(), _HeadVAD(), _TextSTT(text), stop))
            await asyncio.sleep(0.05)
            stop.set()
            await asyncio.wait_for(task, 2)
        return fsm, buffer.getvalue(), duck, pause

    async def test_music_mode_control_text_not_swallowed(self):
        mode = MusicMode()
        mode.enter()
        fsm, _log, _duck, pause = await self._listen("下一首", mode)
        self.assertEqual(fsm.transcripts.qsize(), 1)  # 送 LLM
        self.assertFalse(mode.enabled)
        pause.assert_not_called()

    async def test_stop_music_exits_and_pauses(self):
        mode = MusicMode()
        mode.enter()
        fsm, log, _duck, _pause = await self._listen("停止音乐", mode)
        self.assertEqual(fsm.transcripts.qsize(), 1)
        self.assertFalse(mode.enabled)
        self.assertIn("[MUSIC] 退出听歌模式", log)

    async def test_lyrics_still_ignored_and_never_duck(self):
        mode = MusicMode()
        mode.enter()
        fsm, log, duck, _pause = await self._listen("我要飞得更高", mode)
        self.assertEqual(fsm.transcripts.qsize(), 0)
        self.assertIn("[MUSIC] 忽略歌词片段", log)
        duck.assert_not_called()  # 听歌模式歌词不触发降音
        self.assertTrue(mode.enabled)

    async def test_normal_mode_ducks_on_speech_onset(self):
        mode = MusicMode()
        fsm, _log, duck, _pause = await self._listen("你好", mode)
        self.assertEqual(fsm.transcripts.qsize(), 1)
        duck.assert_called_once()


class PauseOnStopTest(unittest.IsolatedAsyncioTestCase):
    async def test_stop_invokes_pause_on_thread(self):
        mode = MusicMode()
        mode.enter()
        fsm = main.ReachyFSM(FakeMini())
        frames = [np.full(480, 0.05, dtype=np.float32)] * 30
        stop = asyncio.Event()
        with patch("brain.runtime.music", mode), \
                patch("brain.runtime.player_control.pause_playback",
                      new=Mock(return_value="暂停成功。")) as pause, \
                contextlib.redirect_stdout(io.StringIO()):
            task = asyncio.create_task(fsm.listen_loop(
                _FrameDuplex(frames), _HeadVAD(), _HeadVAD(), _TextSTT("停止音乐"), stop))
            await asyncio.sleep(0.1)
            stop.set()
            await asyncio.wait_for(task, 2)
        pause.assert_called_once()


if __name__ == "__main__":
    unittest.main()
