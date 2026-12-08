"""brain/music.py — 听歌模式：歌词静默丢弃，只保留唤醒词与退出。

由云端 Tool Calling（`set_music_mode`）或本地 `stop` 手势切换；进入后 VAD/STT
照常工作，但歌词不进 LLM、不打断律动；持续无节拍超时自动退出。
"""

from __future__ import annotations

import re
import time

from config import config

EXIT_WORDS = ("小瑞", "大瑞", "瑞", "停", "别动", "退出", "别唱")
MUSIC_PROMPT = ("用户只要提到「放首歌 / 放音乐 / 跟着这首歌动 / 跟着动 / 听歌模式 / 音乐模式 / 继续听歌」，"
                "每次都必须调用 set_music_mode(enabled=True)，不要假设当前仍在听歌模式；"
                "说「退出听歌 / 别动了 / 停」时调用 set_music_mode(enabled=False)。"
                "听歌期间只跟节拍律动，不要回应歌词。")
# 意图组合（不是死板子串）：放/播/听 + 0~4 字 + 歌/音乐/曲；跟着 + 节奏类；模式词。
_ENTER = re.compile(r"(放|播|听).{0,4}(歌|音乐|曲)|跟着.{0,4}(音乐|节奏|节拍|动|晃|摇)|(音乐|听歌)模式")
_NEGATIVE = re.compile(r"别|不要|停止|停下|退出|关闭|不听")
_SWITCH = re.compile(r"换(一个|个|种)?(动作|风格|跳法|姿势)")
_STOP = re.compile(r"停止音乐|停止播放|别放了|关掉音乐|关音乐|停止唱歌|关掉歌")
ACTIONS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("next", re.compile(r"下一首|下一曲|换一首|切歌|跳过|next")),
    ("previous", re.compile(r"上一首|前一首|回上一首|previous")),
    ("pause", re.compile(r"暂停|先停一下|停一下|安静一下")),
    ("resume", re.compile(r"继续|接着放|恢复播放|继续播放")),
    ("volume_up", re.compile(r"大点声|大声点|音量大|音量加|声音大")),
    ("volume_down", re.compile(r"小点声|小声点|音量小|音量减|声音小")),
)
_VOLUME_SET = re.compile(r"音量(?:调到|设到|到)?\s*(\d{1,3})")
_CONTROL = re.compile(r"暂停|继续|下一首|上一首|切歌|音量|声音|大点声|小点声|"
                      r"退出|关闭音乐|别唱|聊天|聊聊天|聊会天")
_QUESTION = re.compile(r"[？?]|吗|呢|什么|怎么|为什么|哪|谁|几点|多少|能不能|可以帮")
SET_MUSIC = {"type": "function", "function": {
    "name": "set_music_mode",
    "description": "开关听歌模式：开启后只跟节拍律动，不回应歌词；关闭后恢复正常对话。",
    "parameters": {"type": "object", "properties": {"enabled": {"type": "boolean"}},
                   "required": ["enabled"], "additionalProperties": False},
}}


class MusicMode:
    def __init__(self, idle_exit_sec: float = 20.0) -> None:
        self.enabled = False
        self.manual = False   # GUI/语音手动开启：不被“播放器暂停”自动撤回
        self.idle_exit_sec = max(1.0, idle_exit_sec)
        self.sound_floor = config.music_sound_floor
        self._last_sound = 0.0

    def enter(self, now: float | None = None, *, manual: bool = False) -> None:
        stamp = time.monotonic() if now is None else now
        if self.enabled:
            self.manual = self.manual or manual
            return
        from music.director import director

        director.unblock()
        self.enabled, self.manual = True, manual
        self._last_sound = stamp  # 开启即视为刚刚有声，避免切回 LISTENING 首帧秒退
        print("[MUSIC] 进入听歌模式：只跟节拍，不回应歌词", flush=True)

    def exit(self, reason: str) -> None:
        if not self.enabled:
            return
        self.enabled, self.manual = False, False
        print(f"[MUSIC] 退出听歌模式（{reason}）", flush=True)

    def exit_by_user(self, reason: str) -> None:
        self.exit(reason)

    def classify(self, text: str) -> str:
        """听歌模式判决：lyrics / switch / stop / exit / next / previous /
        pause / resume / volume_up / volume_down / volume_set:<n>。"""
        folded = text.casefold().replace(" ", "")
        if _SWITCH.search(folded):
            return "switch"
        if match := _VOLUME_SET.search(folded):
            return f"volume_set:{max(0, min(100, int(match.group(1))))}"
        if _STOP.search(folded):
            return "stop"
        for action, pattern in ACTIONS:
            if pattern.search(folded):
                return action
        if self.wake_word(text) or _CONTROL.search(folded) or _QUESTION.search(folded):
            return "exit"
        return "lyrics"

    def set(self, enabled: bool, now: float | None = None) -> str:
        if enabled:
            self.enter(now)
        else:
            self.exit("工具关闭")
        return "听歌模式已开启" if self.enabled else "听歌模式已关闭"

    def wake_word(self, text: str) -> bool:
        folded = text.casefold().replace(" ", "")
        return any(word in folded for word in EXIT_WORDS)

    def note_sound(self, rms: float, now: float) -> None:
        """RMS 高于底噪即续期：间奏/人声段没锁住拍子也算还有音乐。"""
        if rms >= self.sound_floor:
            self._last_sound = now

    def expired(self, now: float) -> bool:
        return self.enabled and now - self._last_sound >= self.idle_exit_sec

    def enter_phrase(self, text: str) -> bool:
        """本地直通：命中意图组合且不含否定/退出词。"""
        folded = text.casefold().replace(" ", "")
        if _NEGATIVE.search(folded):
            return False
        return bool(_ENTER.search(folded))

    def filter_text(self, text: str) -> str | None:
        """兼容旧接口：lyrics→None（并打印），其余原样返回。"""
        if not self.enabled:
            return text
        verdict = self.classify(text)
        if verdict == "switch":
            self.switch_style()
            return None
        if verdict != "lyrics":
            self.exit_by_user("用户指令")
            return text
        print(f"[MUSIC] 忽略歌词片段：{text}", flush=True)
        return None

    def switch_style(self) -> str:
        from music.director import director

        name = director.rotate_preset()
        print(f"[MUSIC] 手动切换曲风 → {name}", flush=True)
        return name


music = MusicMode(config.music_idle_exit_sec)
