"""motion/jitter.py — 音乐里的小动作：按瞬时动态随机抖一下，不跟 BPM。

BPM 慢摆关掉之后，头部只剩 kick/snare 的大击打，中间会显得僵。这里每 0.18–0.55s
按当时的张力/低频通量抽一个随机小目标（俯仰、偏航、侧倾或天线），0.2–0.35s 内
正弦包络收回，幅度 2–6°再乘动态系数。静音（level 低于底噪）时完全不发。
"""
from __future__ import annotations

import math
import random

FORCE = 0.35             # 动态下限：有音乐就有基本幅度
TENSION_GAIN = 0.40
FLUX_GAIN = 0.60
SILENT_LEVEL = 0.01      # 与 music/loop 一致的静音门槛
SPAN = (0.18, 0.55)      # 两次小动作的间隔
HOLD = (0.18, 0.35)      # 单次包络时长
MAG = (2.0, 6.0)         # 单次幅度（度）


class Jitter:
    def __init__(self, seed: int = 3) -> None:
        self._rng = random.Random(seed)
        self._amp: tuple[float, ...] = (0.0,) * 5
        self._at, self._hold, self._next = -1e9, 0.0, 0.0

    def add(self, pose: tuple[float, ...], features, now: float) -> tuple[float, ...]:
        base = (*(list(pose) + [0.0] * 5)[:5],)
        if features is None or features.paused or features.level < SILENT_LEVEL:
            return base
        if now >= self._next:
            self._next = now + self._rng.uniform(*SPAN)
            dynamism = min(1.0, FORCE + float(features.tension) * TENSION_GAIN
                           + float(features.low_flux) * FLUX_GAIN)
            sign = self._rng.choice((-1.0, 1.0))
            mag = math.radians(self._rng.uniform(*MAG)) * dynamism * sign
            amp = [0.0] * 5
            axis = self._rng.randrange(4)
            amp[axis] = mag
            if axis >= 2:  # 侧倾/天线：另一侧天线反相，看着像晃而不是僵
                amp[4] = -mag
            self._amp = tuple(amp)
            self._at, self._hold = now, self._rng.uniform(*HOLD)
        env = self._envelope(now)
        return tuple(p + a * env for p, a in zip(base, self._amp))

    def _envelope(self, now: float) -> float:
        age = now - self._at
        if age < 0.0 or age >= self._hold:
            return 0.0
        return math.sin(math.pi * age / self._hold) ** 1.5
