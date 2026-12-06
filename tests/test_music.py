"""听歌模式：歌词静默、唤醒词/手势退出、无音乐超时退出、工具切换。"""
import asyncio
import contextlib
import io
import json
import unittest
from unittest.mock import Mock, patch

import httpx
from test_presence import _FrameDuplex, _HeadVAD, _TextSTT
from test_sim import FakeDuplex, FakeMini

import main
from brain.chat import HybridChat
from brain.chat_api import CloudClient, LocalClient
from brain.music import MusicMode


def sse(*deltas):
    events = (f'data: {json.dumps({"choices": [{"delta": d}]})}\n\n' for d in deltas)
    return httpx.Response(200, text="".join(events) + "data: [DONE]\n\n")


class MusicModeTest(unittest.TestCase):
    def test_lyrics_dropped_but_wake_word_passes(self):
        mode = MusicMode(idle_exit_sec=20)
        mode.enter(0.0)
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            self.assertIsNone(mode.filter_text("这是歌词啊"))
        self.assertIn("[MUSIC] 忽略歌词片段：这是歌词啊", buffer.getvalue())
        self.assertTrue(mode.enabled)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(mode.filter_text("小瑞，停一下"), "小瑞，停一下")
        self.assertFalse(mode.enabled)

    def test_sound_refreshes_timeout_even_without_bpm_lock(self):
        mode = MusicMode(idle_exit_sec=20)
        mode.enter(0.0)
        self.assertFalse(mode.expired(19.9))  # 开启即从 now 起算
        mode.note_sound(0.05, 15.0)           # 只要求有声音，不要求锁出 BPM
        self.assertFalse(mode.expired(30.0))
        mode.note_sound(0.001, 20.0)          # 低于底噪不算续期
        self.assertEqual(mode._last_sound, 15.0)
        self.assertTrue(mode.expired(40.0))

    def test_enter_phrase_and_first_frame_no_exit(self):
        mode = MusicMode(idle_exit_sec=20)
        mode.enter(500.0)
        self.assertFalse(mode.expired(500.01))  # 开模式首帧绝不秒退
        self.assertTrue(mode.enter_phrase("进入音乐模式"))
        self.assertTrue(mode.enter_phrase("打开音乐模式吧"))
        self.assertFalse(mode.enter_phrase("今天天气不错"))
        for phrase in ("跟着音乐晃", "跟着节奏晃", "跟着动", "放首歌给你听",
                       "放歌给你听", "听歌吧", "放音乐"):
            with self.subTest(phrase=phrase):
                self.assertTrue(mode.enter_phrase(phrase))


class StatusLineTest(unittest.TestCase):
    def test_locked_and_fallback_lines(self):
        from motion.groove import Groove

        groove = Groove()
        groove.enabled = True
        self.assertEqual(groove.status_line(0.12, 0.08),
                         "[GROOVE] 保底 ~95 BPM (rms=0.1200, low=0.0800)")
        groove.active = True
        groove.bpm = 118.4
        self.assertEqual(groove.status_line(0.2, 0.15),
                         "[GROOVE] 锁拍 ~118 BPM (rms=0.2000, low=0.1500)")


class LyricsDroppedTest(unittest.IsolatedAsyncioTestCase):
    async def _run_listen(self, text):
        fsm = main.ReachyFSM(FakeMini())
        frames = [__import__("numpy").full(480, 0.05, dtype="float32")] * 30
        stop = asyncio.Event()
        task = asyncio.create_task(fsm.listen_loop(
            _FrameDuplex(frames), _HeadVAD(), _HeadVAD(), _TextSTT(text), stop))
        await asyncio.sleep(0.05)
        stop.set()
        await asyncio.wait_for(task, 2)
        return fsm

    async def test_lyrics_dropped_and_wake_word_exits(self):
        mode = MusicMode()
        mode.enter()
        buffer = io.StringIO()
        with patch("brain.runtime.music", mode), contextlib.redirect_stdout(buffer):
            fsm = await self._run_listen("我要飞得更高")
        self.assertEqual(fsm.transcripts.qsize(), 0)
        self.assertTrue(mode.enabled)
        self.assertIn("[MUSIC] 忽略歌词片段：我要飞得更高", buffer.getvalue())
        buffer = io.StringIO()
        with patch("brain.runtime.music", mode), contextlib.redirect_stdout(buffer):
            fsm = await self._run_listen("小瑞别唱了")
        self.assertEqual(fsm.transcripts.qsize(), 1)
        self.assertFalse(mode.enabled)


class GestureExitTest(unittest.TestCase):
    def test_stop_gesture_leaves_music_without_interrupting(self):
        mode = MusicMode()
        mode.enter()
        fsm = main.ReachyFSM(FakeMini())
        fsm._duplex = Mock(spec=FakeDuplex)
        buffer = io.StringIO()
        with patch("brain.runtime.music", mode), contextlib.redirect_stdout(buffer):
            fsm.react_gesture("stop", 1.0)
        self.assertFalse(mode.enabled)
        self.assertIn("[GESTURE] 触发 stop", buffer.getvalue())
        fsm._duplex.clear_spk.assert_not_called()
        self.assertFalse(fsm._interrupt.is_set())


class AutoExitTest(unittest.IsolatedAsyncioTestCase):
    async def test_motion_loop_exits_when_no_beat(self):
        mode = MusicMode(idle_exit_sec=1)
        mode.enter(0.0)
        fsm = main.ReachyFSM(FakeMini())
        stop = asyncio.Event()
        buffer = io.StringIO()
        with patch("brain.motion_loop.music", mode), contextlib.redirect_stdout(buffer):
            task = asyncio.create_task(fsm.motion_loop(stop, None))
            await asyncio.sleep(0.2)
            stop.set()
            await asyncio.wait_for(task, 2)
        self.assertFalse(mode.enabled)
        self.assertIn("退出听歌模式（音乐停止", buffer.getvalue())


class ToolFlagTest(unittest.TestCase):
    def test_empty_arguments_default_to_enabled(self):
        from brain.cloud_turn import _flag

        def call(arguments):
            return {"function": {"name": "set_music_mode", "arguments": arguments}}

        self.assertTrue(_flag(call("")))
        self.assertTrue(_flag(call("{}")))
        self.assertTrue(_flag(call("not-json")))
        self.assertTrue(_flag(call('{"enabled": true}')))
        self.assertFalse(_flag(call('{"enabled": false}')))


class MusicToolTest(unittest.IsolatedAsyncioTestCase):
    async def test_set_music_mode_tool_toggles_singleton(self):

        requests = []
        local = Mock(spec=LocalClient, model="local")

        def handler(request):
            body = json.loads(request.content)
            requests.append(body)
            if len(requests) == 1:
                return sse({"tool_calls": [{"index": 0, "id": "call_m", "function": {
                    "name": "set_music_mode", "arguments": '{"enabled":true}'}}]})
            return sse({"content": "好，我跟着节拍。"})

        mode = MusicMode()
        mode.exit("测试重置")
        buffer = io.StringIO()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with patch("brain.chat_api._cloud_session", return_value=client), \
                    patch("brain.cloud_turn.music_mode.music", mode), \
                    patch("brain.chat_api.vision_available", return_value=False), \
                    contextlib.redirect_stdout(buffer):
                chat = HybridChat(mode="auto", local=local, cloud=CloudClient("t", "deepseek-chat"))
                text = [seg async for seg in chat.stream_sentences("放首歌给你听")]
        self.assertTrue(mode.enabled)
        self.assertIn("节拍", "".join(text))
        self.assertIn("set_music_mode", [t["function"]["name"] for t in requests[0]["tools"]])
        self.assertIn("[TOOL] 调用 set_music_mode enabled=True", buffer.getvalue())
        self.assertIn("set_music_mode", requests[0]["messages"][0]["content"])


if __name__ == "__main__":
    unittest.main()
