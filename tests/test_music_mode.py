"""听歌模式：控制词汇库直执、歌词丢弃、提问退出交 LLM、默认音乐模式。"""
import asyncio
import contextlib
import io
import unittest
from unittest.mock import patch

import numpy as np
from test_presence import _FrameDuplex, _HeadVAD, _TextSTT
from test_sim import FakeMini

import main
from brain.music import MusicMode
from music.director import Director
from music.metadata import Playback


def _play(playing=True, volume=60, track_id="t1"):
    return Playback("Song", "Artist", "Album", playing, track_id=track_id, volume=volume)


class ClassifyTest(unittest.TestCase):
    def setUp(self):
        self.mode = MusicMode()

    def test_control_vocabulary(self):
        cases = {
            "我要飞得更高": "lyrics",
            "暂停": "pause",
            "停一下": "pause",
            "下一首": "next",
            "换一首": "next",
            "上一首": "previous",
            "继续": "resume",
            "大点声": "volume_up",
            "声音小一点": "volume_down",
            "音量调到42": "volume_set:42",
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

    def test_exit_by_user_just_exits(self):
        self.mode.enabled = True
        with contextlib.redirect_stdout(io.StringIO()):
            self.mode.exit_by_user("测试")
        self.assertFalse(self.mode.enabled)


class DirectorDefaultModeTest(unittest.TestCase):
    def test_playing_with_sound_means_music_mode(self):
        director = Director()
        decision = director.tick(_play(), None, 0.0)
        self.assertTrue(decision.music_mode)
        self.assertFalse(decision.blocked)

    def test_paused_or_zero_volume_is_not_music_mode(self):
        director = Director()
        self.assertFalse(director.tick(_play(playing=False), None, 0.0).music_mode)
        self.assertFalse(director.tick(_play(volume=0), None, 1.0).music_mode)
        self.assertTrue(director.tick(_play(volume=1), None, 2.0).music_mode)


class RuntimeGateTest(unittest.IsolatedAsyncioTestCase):
    async def _listen(self, text, mode):
        fsm = main.ReachyFSM(FakeMini())
        frames = [np.full(480, 0.05, dtype=np.float32)] * 30
        stop = asyncio.Event()
        buffer = io.StringIO()
        with patch("brain.runtime.music", mode), \
                patch("brain.music_intent.music", mode), \
                contextlib.redirect_stdout(buffer):
            task = asyncio.create_task(fsm.listen_loop(
                _FrameDuplex(frames), _HeadVAD(), _HeadVAD(), _TextSTT(text), stop))
            await asyncio.sleep(0.05)
            stop.set()
            await asyncio.wait_for(task, 2)
        return fsm, buffer.getvalue()

    async def test_next_track_executes_locally(self):
        mode = MusicMode()
        mode.enter()
        with patch("brain.music_intent.player_control.next_track",
                   return_value="切下一首成功。"):
            fsm, log = await self._listen("下一首", mode)
        self.assertEqual(fsm.transcripts.qsize(), 0)  # 本地执行，不交 LLM
        self.assertFalse(mode.enabled)
        self.assertIn("[MUSIC] 执行 next", log)

    async def test_stop_music_exits_and_pauses(self):
        mode = MusicMode()
        mode.enter()
        with patch("brain.music_intent.player_control.pause_playback",
                   return_value="暂停成功。"):
            fsm, log = await self._listen("停止音乐", mode)
        self.assertEqual(fsm.transcripts.qsize(), 0)
        self.assertFalse(mode.enabled)
        self.assertIn("[MUSIC] 退出听歌模式", log)

    async def test_question_exits_and_reaches_llm(self):
        mode = MusicMode()
        mode.enter()
        fsm, _log = await self._listen("现在几点了？", mode)
        self.assertEqual(fsm.transcripts.qsize(), 1)
        self.assertFalse(mode.enabled)

    async def test_lyrics_still_ignored(self):
        mode = MusicMode()
        mode.enter()
        fsm, log = await self._listen("我要飞得更高", mode)
        self.assertEqual(fsm.transcripts.qsize(), 0)
        self.assertIn("[MUSIC] 忽略歌词片段", log)
        self.assertTrue(mode.enabled)

    async def test_normal_mode_passes_text(self):
        mode = MusicMode()
        fsm, _log = await self._listen("你好", mode)
        self.assertEqual(fsm.transcripts.qsize(), 1)


if __name__ == "__main__":
    unittest.main()
