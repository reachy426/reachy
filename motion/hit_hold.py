"""鼓点瞬态保持：onset 后 180ms 快起慢落，避免 50Hz 里只闪一帧。

不替换 audio_dsp 的 kick/snare 通量，只在它触发后把动作撑住。
幅度对齐官方动作库实测值（simple_nod 俯仰 ±20°，pendulum_swing 侧倾 ±25°）：
底鼓低头 + 侧倾左右交替，军鼓甩头，踩镲甩天线，形成摇头晃脑而不是抖一下。
"""
from __future__ import annotations

import math

HOLD = 0.18
HAT_HOLD = 0.10
ATTACK = 0.3  # 前 30% 起势，后 70% 衰减：瞬态够狠，收势不硬停
KICK_PITCH = math.radians(15.0)
KICK_ROLL = math.radians(8.0)
SNARE_ROLL = math.radians(15.0)
SNARE_YAW = math.radians(10.0)
HAT_ANTENNA = math.radians(12.0)
ANTENNA_KICK = math.radians(10.0)


class HitHold:
    def __init__(self) -> None:
        self._kick_at = self._snare_at = self._hat_at = -1e9
        self._flip = 1.0  # 每次击打换边：左右交替，才像晃头

    def _env(self, now: float, at: float, hold: float) -> float:
        age = now - at
        if age < 0 or age >= hold:
            return 0.0
        rise = hold * ATTACK
        if age < rise:
            return (age / rise) ** 0.8
        return ((hold - age) / (hold - rise)) ** 1.6

    def note(self, features, now: float) -> None:
        if features is None or features.paused:
            return
        if features.kick >= 0.5 and now - self._kick_at >= 0.22:
            self._kick_at = now
            self._flip = -self._flip
            print("[BEAT] kick", flush=True)
        if features.snare >= 0.5 and now - self._snare_at >= 0.22:
            self._snare_at = now
            self._flip = -self._flip
            print("[BEAT] snare", flush=True)
        hat = getattr(features, "hat", 0.0)
        if hat >= 0.5 and now - self._hat_at >= 0.12:
            self._hat_at = now

    def add(self, pose: tuple[float, ...], now: float) -> tuple[float, float, float, float, float]:
        pitch, yaw, roll, right, left = pose
        kick, snare = self._env(now, self._kick_at, HOLD), self._env(now, self._snare_at, HOLD)
        hat = self._env(now, self._hat_at, HAT_HOLD)
        flip = self._flip
        return (
            pitch + KICK_PITCH * kick,
            yaw + SNARE_YAW * flip * snare,
            roll + (KICK_ROLL * kick + SNARE_ROLL * snare) * flip,
            right + HAT_ANTENNA * hat + ANTENNA_KICK * kick,
            left - HAT_ANTENNA * hat + ANTENNA_KICK * kick,
        )
