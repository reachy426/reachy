"""听歌模式：明确指令直执、普通语音仅字幕、临时语音聊天。"""
import asyncio
import contextlib
import io
import unittest
from unittest.mock import Mock, patch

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
            "我要飞得更高": "transcript",
            "暂停": "pause",
            "停一下": "pause",
            "下一首": "next",
            "换一首": "next",
            "上一首": "previous",
            "继续": "resume",
            "大点声": "volume_up",
            "声音小一点": "volume_down",
            "音量调到42": "volume_set:42",
            "现在几点了？": "transcript",
            "聊聊天吧": "transcript",
            "小瑞": "transcript",
            "为什么不播下一首？": "transcript",
            "不要切歌": "transcript",
            "小瑞，请暂停音乐。": "pause",
            "退出听歌模式": "exit",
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
        fsm.dialogue = event = Mock()
        frames = [np.full(480, 0.05, dtype=np.float32)] * 30
        stop = asyncio.Event()
        buffer = io.StringIO()
        with patch("brain.runtime.music", mode), patch("brain.listen.music", mode), \
                patch("brain.music_intent.music", mode), \
                contextlib.redirect_stdout(buffer):
            task = asyncio.create_task(fsm.listen_loop(
                _FrameDuplex(frames), _HeadVAD(), _HeadVAD(), _TextSTT(text), stop))
            await asyncio.sleep(0.05)
            stop.set()
            await asyncio.wait_for(task, 2)
        return fsm, buffer.getvalue(), [call.kwargs.get("phase") for call in event.call_args_list]

    async def test_next_track_executes_locally(self):
        mode = MusicMode()
        mode.enter()
        with patch("brain.music_intent.player_control.next_track",
                   return_value="切下一首成功。"):
            fsm, log, phases = await self._listen("下一首", mode)
        self.assertIn("transcript", phases)
        self.assertEqual(fsm.transcripts.qsize(), 0)  # 本地执行，不交 LLM
        self.assertTrue(mode.enabled)
        self.assertIn("[MUSIC] 执行 next", log)

    async def test_stop_music_exits_and_pauses(self):
        mode = MusicMode()
        mode.enter()
        with patch("brain.music_intent.player_control.pause_playback",
                   return_value="暂停成功。"):
            fsm, log, _phases = await self._listen("停止音乐", mode)
        self.assertEqual(fsm.transcripts.qsize(), 0)
        self.assertFalse(mode.enabled)
        self.assertIn("[MUSIC] 退出听歌模式", log)

    async def test_question_and_lyrics_show_subtitles_without_reply_or_interrupt(self):
        mode = MusicMode()
        mode.enter()
        for text in ("现在几点了？", "我要飞得更高", "听歌时也跟我聊天"):
            fsm, log, phases = await self._listen(text, mode)
            self.assertEqual(phases, ["transcript"])
            self.assertNotIn(text, log)
            self.assertEqual(fsm.transcripts.qsize(), 0)
            self.assertTrue(mode.enabled)
            self.assertFalse(mode.voice_chat)

    async def test_typed_opt_in_enables_speech_without_leaving_music(self):
        mode = MusicMode()
        mode.enter()
        with patch("brain.runtime.music", mode):
            self.assertTrue(main.ReachyFSM(FakeMini()).submit_text("听歌时也跟我聊天", Mock()))
        fsm, _log, phases = await self._listen("现在几点了？", mode)
        self.assertEqual(fsm.transcripts.get_nowait(), (None, "现在几点了？"))
        self.assertEqual(phases, ["transcript"])
        self.assertTrue(mode.enabled)

    async def test_normal_mode_passes_text(self):
        mode = MusicMode()
        fsm, _log, _phases = await self._listen("你好", mode)
        self.assertEqual(fsm.transcripts.qsize(), 1)


if __name__ == "__main__":
    unittest.main()


class ManualMusicModeTest(unittest.TestCase):
    """GUI 手动开启：播放器暂停时不能被元数据自动撤回。"""

    @staticmethod
    def _runtime():
        from music.loop import MusicRuntime

        runtime = object.__new__(MusicRuntime)  # 跳过 worker/线程
        runtime._dsp_key = ""
        runtime.dsp = None
        return runtime

    @staticmethod
    def _paused():
        from types import SimpleNamespace

        return SimpleNamespace(music_mode=False, paused=True, groove=False, preset="indie",
                               track="Song", kind="track", pulse=0.0, arc=1.0)

    def test_manual_enter_survives_paused_playback(self):
        from brain.music import music as music_mode

        runtime = self._runtime()
        with contextlib.redirect_stdout(io.StringIO()):
            music_mode.enter(manual=True)
        self.assertTrue(music_mode.manual)
        runtime._apply_mode(self._paused(), 1.0, _play(playing=False))
        self.assertTrue(music_mode.enabled, "手动模式被暂停元数据误撤回")
        music_mode.exit_by_user("测试清理")
        self.assertFalse(music_mode.enabled or music_mode.manual)

    def test_auto_enter_still_yields_to_pause(self):
        from brain.music import music as music_mode

        runtime = self._runtime()
        with contextlib.redirect_stdout(io.StringIO()):
            music_mode.enter()
            runtime._apply_mode(self._paused(), 1.0, _play(playing=False))
        self.assertFalse(music_mode.enabled)
        self.assertFalse(music_mode.manual)

    def test_gui_switch_marks_manual(self):
        from app.session_control import SessionControl
        from brain.music import music as music_mode

        session = object.__new__(SessionControl)
        with contextlib.redirect_stdout(io.StringIO()):
            result = session.music(True)
        self.assertTrue(result["enabled"])
        self.assertTrue(music_mode.manual)
        with contextlib.redirect_stdout(io.StringIO()):
            session.music(False)
        self.assertFalse(music_mode.enabled)
