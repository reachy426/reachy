"""music/director.py — 主线程唯一决策：曲目身份、曲风、播放态（纯逻辑）。"""

from __future__ import annotations

import math
from dataclasses import dataclass

from music.classifier import classify_dsp, classify_genres
from music.genre_lookup import preset_for
from music.metadata import Playback
from music.presets import DEFAULT_PRESET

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
    groove: bool = True
    arc: float = 1.0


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
        self._track = ""
        self._started = 0.0
        self._preset: str | None = None
        self._pulse_at = -1e9
        self._last_mode: bool | None = None
        self._kind = ""
        self._lock: str | None = None   # GUI 手动锁定曲风（切歌不解除）

    def lock(self, name: str) -> str:
        """手动锁定曲风：切歌也保持，直到 unlock。"""
        self._lock = name
        self._preset = name
        return name

    def unlock(self) -> None:
        self._lock = None
        self._preset = None

    @property
    def blocked(self) -> bool:
        return False

    def block(self) -> None:
        return None

    def unblock(self) -> None:
        return None

    def rotate_preset(self) -> str:
        from music.presets import next_name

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
                            bool(features and features.paused), pulse, self._track, False)
        key = track_key(playback)
        if key != self._track:  # 新曲：一次脉冲 + 重评曲风
            self._track, self._started = key, now
            self._preset = self._lock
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
        # 只要没暂停、音量不为 0，就默认音乐模式
        playing = playback.is_playing and (playback.volume is None or playback.volume > 0)
        if not playing:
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
        if exact := preset_for(playback.artist):
            self._preset = exact
            return
        waited = now - self._started
        if waited < self.classify_wait:
            return
        enough_audio = bool(features) and features.seq >= int(AUDIO_MIN_SEC / 0.03)
        if enough_audio or waited >= self.classify_max:
            self._preset = classify_dsp(bpm, low_ratio)


director = Director()
