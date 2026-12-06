"""motion/onsets.py — L3：每频段自适应门限（Median+MAD）与迟滞点火状态机。

门限只看最近 1.2s：T = median + k·MAD + δ_min，对突发脉冲不敏感，静音时靠 δ_min
兜底；强度 = clip((F - T) / (3·MAD), 0, 1)。点火机严格 REARM < FIRE，
并用 ±1 帧局部峰值确认（NMS）避免同一击打多帧重复出击。
"""
from __future__ import annotations

from collections import deque

import numpy as np

WINDOW = 120          # 1.2s @ 100Hz
DELTA_MIN = 0.015
SPAN = 3.0           # 归一化分母
FIRE, REARM = 0.32, 0.16
DEAD_FRACTION = 0.35  # 死区 ≤ 0.35 个十六分音符


class BandOnsets:
    """12 维频段的 Median/MAD 归一化（无状态判定，只出强度）。"""

    def __init__(self, n_bands: int = 12) -> None:
        self.n = n_bands
        self._hist = [deque(maxlen=WINDOW) for _ in range(n_bands)]

    def reset(self) -> None:
        for row in self._hist:
            row.clear()

    def strengths(self, flux: tuple[float, ...], k: tuple[float, ...]) -> tuple[float, ...]:
        out = []
        for i, value in enumerate(flux[: self.n]):
            row = self._hist[i]
            row.append(float(value))
            if len(row) < 12:  # 冷启动：先攒窗，避免首帧全部点火
                out.append(0.0)
                continue
            arr = np.fromiter(row, dtype=np.float64, count=len(row))
            med = float(np.median(arr))
            mad = float(np.median(np.abs(arr - med))) + 1e-9
            thr = med + k[i] * mad + DELTA_MIN
            out.append(float(min(1.0, max(0.0, (value - thr) / (SPAN * mad)))))
        return tuple(out)


class Trigger:
    """单鼓件点火：±1 帧局部峰值确认（NMS）+ FIRE/REARM 迟滞 + 固定死区。

    只在「上一帧严格高于再前一帧、且不低于当前帧」时点火，也就是上一帧是局部峰；
    事件时间戳用峰值帧，所以确认本身不引入额外延迟（只是晚一帧发出）。
    """
    def __init__(self, dead_s: float) -> None:
        self.base_dead = dead_s
        self._last = -1e9
        self._armed = True
        self._prev2 = 0.0      # t-2 帧得分
        self._prev = 0.0       # t-1 帧得分
        self._prev_at = 0.0    # t-1 帧时刻
        self._last_peak = 0.0

    def dead_time(self, bpm: float) -> float:
        period = 60.0 / bpm if bpm and bpm > 0 else 0.5
        return min(self.base_dead, DEAD_FRACTION * period / 4.0)

    def fired_at(self) -> float:
        """上一次点火对应的峰值时刻（用于把事件时间戳前移到起音点）。"""
        return max(0.0, self._last_peak)

    def update(self, score: float, now: float, bpm: float = 0.0) -> float:
        """返回点火时的强度（0 表示本帧不点火）；判定的是上一帧是否为局部峰。"""
        score = float(score)
        if not self._armed and score <= REARM and self._prev <= REARM:
            self._armed = True
        out = 0.0
        peak = self._prev
        if (self._armed and now - self._last >= self.dead_time(bpm)
                and peak > self._prev2 and peak >= score and peak >= FIRE):
            self._last, self._last_peak, self._armed = now, self._prev_at, False
            out = peak
        self._prev2, self._prev, self._prev_at = self._prev, score, now
        return out
