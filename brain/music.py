"""brain/music.py — 听歌模式：歌词静默丢弃，只保留唤醒词与退出。

由云端 Tool Calling（`set_music_mode`）或本地 `stop` 手势切换；进入后 VAD/STT
照常工作，但歌词不进 LLM、不打断律动；持续无节拍超时自动退出。
"""

from __future__ import annotations

import time

from config import config

EXIT_WORDS = ("小瑞", "大瑞", "瑞", "停", "别动", "退出", "别唱")
MUSIC_PROMPT = ("用户说「放首歌给你听 / 跟着这首歌动 / 进入听歌模式」时调用 set_music_mode(true)；"
                "说「退出听歌 / 别动了 / 停」时调用 set_music_mode(false)。"
                "听歌期间只跟节拍律动，不要回应歌词。")
SET_MUSIC = {"type": "function", "function": {
    "name": "set_music_mode",
    "description": "开关听歌模式：开启后只跟节拍律动，不回应歌词；关闭后恢复正常对话。",
    "parameters": {"type": "object", "properties": {"enabled": {"type": "boolean"}},
                   "required": ["enabled"], "additionalProperties": False},
}}


class MusicMode:
    def __init__(self, idle_exit_sec: float = 20.0) -> None:
        self.enabled = False
        self.idle_exit_sec = max(1.0, idle_exit_sec)
        self._last_beat = 0.0

    def enter(self, now: float | None = None) -> None:
        stamp = time.monotonic() if now is None else now
        if self.enabled:
            return
        self.enabled = True
        self._last_beat = stamp
        print("[MUSIC] 进入听歌模式：只跟节拍，不回应歌词", flush=True)

    def exit(self, reason: str) -> None:
        if not self.enabled:
            return
        self.enabled = False
        print(f"[MUSIC] 退出听歌模式（{reason}）", flush=True)

    def set(self, enabled: bool, now: float | None = None) -> str:
        if enabled:
            self.enter(now)
        else:
            self.exit("工具关闭")
        return "听歌模式已开启" if self.enabled else "听歌模式已关闭"

    def wake_word(self, text: str) -> bool:
        folded = text.casefold().replace(" ", "")
        return any(word in folded for word in EXIT_WORDS)

    def note_beat(self, now: float) -> None:
        self._last_beat = now

    def expired(self, now: float) -> bool:
        return self.enabled and now - self._last_beat >= self.idle_exit_sec

    def filter_text(self, text: str) -> str | None:
        """听歌模式下：唤醒词放行并退出，其余歌词丢弃（只打印，不进 LLM）。"""
        if not self.enabled:
            return text
        if self.wake_word(text):
            self.exit("唤醒词")
            return text
        print(f"[MUSIC] 忽略歌词片段：{text}", flush=True)
        return None


music = MusicMode(config.music_idle_exit_sec)
