"""鼓点瞬态保持：onset 之后 140ms 衰减，避免 50Hz 里只闪一帧。

不替换 audio_dsp 的 kick/snare 通量，只在它触发后把动作撑住。
分频来自公开鼓转录做法：底鼓 <150Hz 已在 DSP，军鼓中频 180–2500Hz，踩镲 >6kHz。
"""
from __future__ import annotations

import math

HOLD = 0.14
HAT_HOLD = 0.08
KICK_PITCH = math.radians(8.0)
SNARE_YAW = math.radians(6.0)
SNARE_ROLL = math.radians(5.0)
HAT_ANTENNA = math.radians(6.0)


class HitHold:
    def __init__(self) -> None:
        self._kick_at = self._snare_at = self._hat_at = -1e9

    def _env(self, now: float, at: float, hold: float) -> float:
        age = now - at
        if age < 0 or age >= hold:
            return 0.0
        return math.sin(math.pi * (1 - age / hold)) ** 2

    def note(self, features, now: float) -> None:
        if features is None or features.paused:
            return
        if features.kick >= 0.5 and now - self._kick_at >= 0.22:
            self._kick_at = now
            print("[BEAT] kick", flush=True)
        if features.snare >= 0.5 and now - self._snare_at >= 0.22:
            self._snare_at = now
            print("[BEAT] snare", flush=True)
        hat = getattr(features, "hat", 0.0)
        if hat >= 0.5 and now - self._hat_at >= 0.12:
            self._hat_at = now

    def add(self, pose: tuple[float, ...], now: float) -> tuple[float, float, float, float, float]:
        pitch, yaw, roll, right, left = pose
        kick, snare = self._env(now, self._kick_at, HOLD), self._env(now, self._snare_at, HOLD)
        hat = self._env(now, self._hat_at, HAT_HOLD)
        return (
            pitch + KICK_PITCH * kick,
            yaw + SNARE_YAW * snare,
            roll + SNARE_ROLL * snare,
            right + HAT_ANTENNA * hat + KICK_PITCH * 0.4 * kick,
            left - HAT_ANTENNA * hat + KICK_PITCH * 0.4 * kick,
        )
