"""music/loop.py — 把元数据/导演接进 50Hz 循环（本模块不做阻塞 I/O）。"""

from __future__ import annotations

import math

from brain.music import music
from config import config
from music.director import director
from music.metadata import PlaybackWorker, build_source
from music.presets import PRESETS, get
from music.spotify import SpotifyWebApi

STATUS_SEC = 2.5
ZERO = (0.0, 0.0, 0.0, 0.0)


def format_status(preset: str, track: str, bpm: float, groove, features) -> str:
    """状态行永远显示估算 BPM（未锁拍用保底值），便于实机核对电平。"""
    est = bpm if bpm > 0 else 95.0
    conf = getattr(groove, "confidence", 0.0)
    agc = getattr(features, "tension", 1.0) if features else 1.0
    rms = getattr(features, "level", 0.0) if features else 0.0
    return (f"[GROOVE] 曲风={preset} 曲目={track or '-'} | est=~{est:.0f} BPM "
            f"(conf={conf:.2f}, agc={agc:.2f}, rms={rms:.3f})")


class MusicRuntime:
    """持有后台 worker + 导演；每 tick 输出 (律动偏移, 机身附加角, 状态行)。"""

    def __init__(self) -> None:
        api = SpotifyWebApi(config.spotify_client_id) if config.spotify_client_id else None
        self.worker = PlaybackWorker(build_source(api=api))
        self.worker.start()
        self.preset_name = "indie"
        self._next_status = 0.0

    def _apply_mode(self, decision, now: float) -> None:
        if decision.music_mode is True and not music.enabled:
            music.enter(now)
        elif decision.music_mode is False and music.enabled:
            music.exit("播放器暂停" if decision.paused else "播放器停止")

    def tick(self, now: float, t: float, features, groove) -> tuple[tuple, float, str]:
        playback = self.worker.snapshot()
        decision = director.tick(playback, features, now, bpm=groove.bpm,
                                 low_ratio=min(1.0, float(features.low_flux) * 20.0) if features else 0.0)
        self._apply_mode(decision, now)
        self.preset_name = decision.preset
        preset = get(decision.preset)
        beat = ZERO
        if features is not None and not features.paused and music.enabled:
            beat = groove.pose_at(t, features, preset)
        bpm = groove.bpm if groove.locked else 95.0
        body = math.radians(preset.body_yaw) * math.sin(2 * math.pi * (bpm / 60.0) * t) * 0.5
        status = ""
        if now >= self._next_status:
            status = format_status(decision.preset, decision.track, bpm, groove, features)
            self._next_status = now + STATUS_SEC
        return beat, body, status

    def close(self) -> None:
        self.worker.stop()


PRESET_NAMES = tuple(PRESETS)
