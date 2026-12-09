"""听歌模式：明确指令、临时语音聊天、无音乐超时退出。"""
import json
import unittest

import httpx

from brain.music import MusicMode


def sse(*deltas):
    events = (f'data: {json.dumps({"choices": [{"delta": d}]})}\n\n' for d in deltas)
    return httpx.Response(200, text="".join(events) + "data: [DONE]\n\n")


class MusicModeTest(unittest.TestCase):
    def test_voice_chat_requires_typed_opt_in_each_time(self):
        mode = MusicMode(idle_exit_sec=20)
        self.assertFalse(mode.configure_voice_chat("听歌时也跟我聊天"))
        mode.enter(0.0)
        self.assertFalse(mode.voice_chat)
        self.assertTrue(mode.configure_voice_chat("小瑞，听歌时也跟我聊天！"))
        mode.enter(manual=True)
        self.assertTrue(mode.voice_chat)
        self.assertTrue(mode.configure_voice_chat("听歌时只显示字幕"))
        self.assertFalse(mode.voice_chat)
        self.assertTrue(mode.configure_voice_chat("听歌时也跟我聊天"))
        mode.exit("test")
        mode.enter()
        self.assertFalse(mode.voice_chat)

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
                       "放歌给你听", "听歌吧", "放音乐", "放歌给他听", "放手歌给你听",
                       "放点音乐", "播点曲子"):
            with self.subTest(phrase=phrase):
                self.assertTrue(mode.enter_phrase(phrase))
        for phrase in ("别放歌了", "不要放音乐", "停止播放", "退出听歌模式",
                       "关闭音乐模式", "不听歌"):
            with self.subTest(phrase=phrase):
                self.assertFalse(mode.enter_phrase(phrase))


if __name__ == "__main__":
    unittest.main()
