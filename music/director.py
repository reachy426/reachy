"""music/director.py — 主线程唯一决策点（纯逻辑，无 I/O）。

曲目身份 → 每曲锁定一次曲风 → 播放/暂停映射音乐模式 → 换歌脉冲。
用户 stop（口语/手势）优先级最高：block 后不再自动进入，直到新曲或手动开启。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from music.classifier import classify_dsp, classify_genres
from music.metadata import Playback
from music.presets import DEFAULT_PRESET, next_name

PULSE_SEC = 1.2
PULSE_RISE = 0.25
PULSE_TAU = 0.24
CLASSIFY_WAIT = 4.0
CLASSIFY_MAX = 8.0
AUDIO_MIN_SEC = 4.0


@dataclass(frozen=True)
class Decision:
    preset: str = DEFAULT_PRESET
    music_mode: bool | None = None
    paused: bool = False
    pulse: float = 0.0
    track: str = ""
    blocked: bool = False
    kind: str = "track"
    groove: bool = True     # False=播客/广告：只静音陪伴，不律动
    arc: float = 1.0        # 前奏渐强 / 尾奏渐收


def arc_gain(progress_ms: int, duration_ms: int, intro_ms: int = 12_000,
             outro_ms: int = 12_000) -> float:
    """<12s 渐强 0.45→1.0，最后 12s 渐收 1.0→0.5，无时长信息给 1.0。"""
    if duration_ms <= 0:
        return 1.0
    progress = max(0, min(int(progress_ms), int(duration_ms)))
    if progress < intro_ms:
        return 0.45 + 0.55 * (progress / intro_ms)
    remain = duration_ms - progress
    if remain < outro_ms:
        return max(0.5, 0.5 + 0.5 * (remain / outro_ms))
    return 1.0


def track_key(playback: Playback) -> str:
    return playback.track_id or f"{playback.name}|{playback.artist}|{playback.album}"


class Director:
    def __init__(self, *, classify_wait: float = CLASSIFY_WAIT,
                 classify_max: float = CLASSIFY_MAX) -> None:
        self.classify_wait = classify_wait
        self.classify_max = classify_max
        self._user_stopped = False
        self._track = ""
        self._started = 0.0
        self._preset: str | None = None
        self._pulse_at = -1e9
        self._last_mode: bool | None = None
        self._kind = ""

    @property
    def blocked(self) -> bool:
        return self._user_stopped

    def block(self) -> None:
        """用户 stop（口语/手势）：锁定退出，直到明确要求或停止后重新播放。"""
        self._user_stopped = True

    user_stop = block

    def unblock(self) -> None:
        self._user_stopped = False

    def rotate_preset(self) -> str:
        """手动「换个动作」：轮切下一套曲风，并锁定在当前曲目。"""
        self._preset = next_name(self._preset)
        return self._preset

    def _pulse(self, now: float) -> float:
        dt = now - self._pulse_at
        if dt < 0 or dt >= PULSE_SEC:
            return 0.0
        if dt < PULSE_RISE:
            return dt / PULSE_RISE
        return math.exp(-(dt - PULSE_RISE) / PULSE_TAU)

    def tick(self, playback: Playback | None, features, now: float, *,
             bpm: float = 0.0, low_ratio: float = 0.0) -> Decision:
        pulse = self._pulse(now)
        if playback is None:  # 未知：不伪造暂停，交给麦克风两级逻辑
            return Decision(self._preset or DEFAULT_PRESET, None,
                            bool(features and features.paused), pulse, self._track,
                            self._user_stopped)
        key = track_key(playback)
        if key != self._track:  # 新曲：一次脉冲 + 解锁 + 重评曲风
            self._track, self._started = key, now
            self._preset = None
            self._kind = ""
            self._pulse_at = now
            pulse = self._pulse(now)
        kind = playback.kind or "track"
        groove = kind == "track"
        arc = arc_gain(playback.progress_ms, playback.duration_ms) if groove else 1.0
        if kind != self._kind:
            self._kind = kind
            if kind == "episode":
                print("[META] 播客模式：静音陪伴", flush=True)
            elif kind == "ad":
                print("[META] 广告中：暂停律动", flush=True)
        if not playback.is_playing:
            self._user_stopped = False  # 停止后重新播放视为新会话
        if self._user_stopped:
            self._last_mode = False
            return Decision(self._preset or DEFAULT_PRESET, False, True, pulse, key, True,
                            kind, groove, arc)
        if not playback.is_playing:
            self._last_mode = False
            return Decision(self._preset or DEFAULT_PRESET, False, True, pulse, key, False,
                            kind, groove, arc)
        self._classify(playback, features, now, bpm, low_ratio)
        self._last_mode = True
        return Decision(self._preset or DEFAULT_PRESET, True, False, pulse, key, False,
                        kind, groove, arc)

    def _classify(self, playback: Playback, features, now: float,
                  bpm: float, low_ratio: float) -> None:
        if self._preset is not None:
            return
        if playback.genres:
            best, _score = classify_genres(list(playback.genres))
            if best:
                self._preset = best
                return
        waited = now - self._started
        if waited < self.classify_wait:
            return
        enough_audio = bool(features) and features.seq >= int(AUDIO_MIN_SEC / 0.03)
        if enough_audio or waited >= self.classify_max:
            self._preset = classify_dsp(bpm, low_ratio)


director = Director()
