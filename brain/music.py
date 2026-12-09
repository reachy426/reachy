"""听歌模式与明确的播放指令；每次进入默认只转写，不发起语音对话。"""

from __future__ import annotations

import re
import time

from config import config

MUSIC_PROMPT = ("仅当用户明确要求放歌、跟着节拍动或进入听歌模式，才调用 set_music_mode(enabled=True)；"
                "明确要求退出听歌时调用 set_music_mode(enabled=False)。聊天或讨论音乐时不切换模式。")
# 意图组合（不是死板子串）：放/播/听 + 0~4 字 + 歌/音乐/曲；跟着 + 节奏类；模式词。
_ENTER = re.compile(r"(放|播|听).{0,4}(歌|音乐|曲)|跟着.{0,4}(音乐|节奏|节拍|动|晃|摇)|(音乐|听歌)模式")
_NEGATIVE = re.compile(r"别|不要|停止|停下|退出|关闭|不听")
_SWITCH = re.compile(r"换(一个|个|种)?(动作|风格|跳法|姿势)")
_STOP = re.compile(r"停止音乐|停止播放|别放了|关掉音乐|关音乐|停止唱歌|关掉歌")
_EXIT = re.compile(r"(退出|关闭|结束)(音乐|听歌)(模式)?|别动了|停止律动")
ACTIONS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("next", re.compile(r"下一首|下一曲|换一首|切歌|跳过|next")),
    ("previous", re.compile(r"上一首|前一首|回上一首|previous")),
    ("pause", re.compile(r"暂停(?:播放|音乐)?|先停一下|停一下|安静一下|pause")),
    ("resume", re.compile(r"继续|接着放|恢复播放|继续播放|resume")),
    ("volume_up", re.compile(r"大点声|大声点|音量大|音量加|声音大")),
    ("volume_down", re.compile(r"小点声|小声点|音量小|音量减|声音小(?:一点)?")),
)
_VOLUME_SET = re.compile(r"音量(?:调到|设到|到)?(\d{1,3})%?")
_ADDRESS = re.compile(r"^(?:(?:小瑞|大瑞)[，,、：:]*|请)+")
_CHAT_ON = {"听歌时也跟我聊天", "音乐模式也跟我聊天", "音乐模式跟我聊天", "开启音乐模式语音聊天",
            "enablevoicechatwhilelisteningtomusic"}
_CHAT_OFF = {"听歌时只显示字幕", "音乐模式只显示字幕", "关闭音乐模式语音聊天",
             "disablevoicechatwhilelisteningtomusic"}
SET_MUSIC = {"type": "function", "function": {
    "name": "set_music_mode",
    "description": "开关听歌模式：开启后只跟节拍律动，不回应歌词；关闭后恢复正常对话。",
    "parameters": {"type": "object", "properties": {"enabled": {"type": "boolean"}},
                   "required": ["enabled"], "additionalProperties": False},
}}


def _command(text: str) -> str:
    return _ADDRESS.sub("", "".join(text.casefold().split())).rstrip("。.!！吧")


class MusicMode:
    def __init__(self, idle_exit_sec: float = 20.0) -> None:
        self.enabled = False
        self.manual = False   # GUI/语音手动开启：不被“播放器暂停”自动撤回
        self.voice_chat = False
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
        self.enabled, self.manual, self.voice_chat = True, manual, False
        self._last_sound = stamp  # 开启即视为刚刚有声，避免切回 LISTENING 首帧秒退
        print("[MUSIC] 进入听歌模式：语音默认仅字幕与播放指令", flush=True)

    def exit(self, reason: str) -> None:
        if not self.enabled:
            return
        self.enabled = self.manual = self.voice_chat = False
        print(f"[MUSIC] 退出听歌模式（{reason}）", flush=True)

    def exit_by_user(self, reason: str) -> None:
        self.exit(reason)

    def classify(self, text: str) -> str:
        """只把整句明确指令交给播放器，避免聊天里提到关键词也触发。"""
        folded = _command(text)
        if _SWITCH.fullmatch(folded):
            return "switch"
        if match := _VOLUME_SET.fullmatch(folded):
            return f"volume_set:{min(100, int(match.group(1)))}"
        if _STOP.fullmatch(folded):
            return "stop"
        if _EXIT.fullmatch(folded):
            return "exit"
        for action, pattern in ACTIONS:
            if pattern.fullmatch(folded):
                return action
        return "transcript"

    def configure_voice_chat(self, typed: str) -> bool:
        if not self.enabled:
            return False
        command = _command(typed)
        if command not in _CHAT_ON and command not in _CHAT_OFF:
            return False
        self.voice_chat = command in _CHAT_ON
        return True

    def set(self, enabled: bool, now: float | None = None) -> str:
        if enabled:
            self.enter(now)
        else:
            self.exit("工具关闭")
        return "听歌模式已开启" if self.enabled else "听歌模式已关闭"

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

    def switch_style(self) -> str:
        from music.director import director

        name = director.rotate_preset()
        print(f"[MUSIC] 手动切换曲风 → {name}", flush=True)
        return name


music = MusicMode(config.music_idle_exit_sec)
