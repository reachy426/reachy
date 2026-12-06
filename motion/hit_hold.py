"""鼓点瞬态保持：onset 后 300ms 快起慢落，避免 50Hz 里只闪一帧。

不替换 audio_dsp 的 kick/snare 通量，只在它触发后把动作撑住。
幅度对齐官方动作库实测值（simple_nod 俯仰 ±20°，pendulum_swing 侧倾 ±25°）：
底鼓低头 + 侧倾左右交替，军鼓甩头，踩镲甩天线，形成摇头晃脑而不是抖一下。
"""
from __future__ import annotations

import math

from motion.safety import clamp_sym, stewart_clamp

HOLD = 0.30
HAT_HOLD = 0.10
ATTACK = 0.3  # 前 30% 起势，后 70% 衰减：瞬态够狠，收势不硬停
KICK_PITCH = math.radians(22.0)
KICK_ROLL = math.radians(12.0)
SNARE_ROLL = math.radians(20.0)
SNARE_YAW = math.radians(14.0)
HAT_ANTENNA = math.radians(7.0)   # 踩镲只动天线，反相 ±7°，不碰头部平台
ANTENNA_CAP = math.radians(35.0)
TOM_ROLL = math.radians(4.0)
THRESHOLD = 0.42      # 上升沿 + 低门槛：只认突刺起点，一个鼓点只触发一次
SNARE_GAP = 1.8
ANTENNA_KICK = math.radians(14.0)


class HitHold:
    def __init__(self) -> None:
        self._kick_at = self._snare_at = self._hat_at = self._tom_at = -1e9
        self._flip = 1.0  # 每次击打换边：左右交替，才像晃头
        self._prev = (0.0, 0.0, 0.0, 0.0)  # kick/snare/hat/tom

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
        hat = getattr(features, "hat", 0.0)
        tom = getattr(features, "tom", 0.0)
        kick, snare = features.kick, features.snare
        prev_kick, prev_snare, prev_hat, prev_tom = self._prev
        self._prev = (kick, snare, hat, tom)
        if kick >= THRESHOLD and kick > prev_kick and now - self._kick_at >= 0.18:
            self._kick_at = now
            self._flip = -self._flip
            print(f"[BEAT] kick {kick:.2f}", flush=True)
        if snare >= THRESHOLD and snare > prev_snare and now - self._snare_at >= SNARE_GAP:
            self._snare_at = now
            self._flip = -self._flip
            print(f"[BEAT] snare {snare:.2f}", flush=True)
        if hat >= THRESHOLD and hat > prev_hat and now - self._hat_at >= 0.10:
            self._hat_at = now
        if tom >= THRESHOLD and tom > prev_tom and now - self._tom_at >= 0.22:
            self._tom_at = now

    def kick_env(self, now: float) -> float:
        """底鼓包络 0–1：给机身扭动用（BPM 慢摆已关，机身只跟鼓）。"""
        return self._env(now, self._kick_at, HOLD)

    def add(self, pose: tuple[float, ...], now: float) -> tuple[float, float, float, float, float]:
        pitch, yaw, roll, right, left = (*pose[:5], 0.0, 0.0, 0.0, 0.0)[:5]
        kick, snare = self._env(now, self._kick_at, HOLD), self._env(now, self._snare_at, HOLD)
        hat, tom = self._env(now, self._hat_at, HAT_HOLD), self._env(now, self._tom_at, HOLD)
        flip = self._flip
        pitch, roll = stewart_clamp(
            pitch + KICK_PITCH * kick,
            roll + (KICK_ROLL * kick + SNARE_ROLL * snare) * flip + TOM_ROLL * tom)
        return (
            pitch,
            yaw + SNARE_YAW * flip * snare,
            roll,
            clamp_sym(right + HAT_ANTENNA * hat + ANTENNA_KICK * kick, ANTENNA_CAP),
            clamp_sym(left - HAT_ANTENNA * hat + ANTENNA_KICK * kick, ANTENNA_CAP),
        )
