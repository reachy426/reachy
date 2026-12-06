"""motion/onsets.py — L3：每频段自适应门限（Median+MAD）与迟滞点火状态机。

门限只看最近 1.2s：T = median + k·MAD + δ_min，对突发脉冲不敏感，静音时靠 δ_min
兜底；强度 = clip((F - T) / (3·MAD), 0, 1)。点火机严格 REARM < FIRE，
并带 10ms 峰值确认延迟与 BPM 联动的最小死区。
"""
from __future__ import annotations

from collections import deque

import numpy as np

WINDOW = 120          # 1.2s @ 100Hz
DELTA_MIN = 0.015
SPAN = 3.0           # 归一化分母
FIRE, REARM = 0.32, 0.16
PEAK_CONFIRM = 1      # 帧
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
    """单鼓件迟滞点火：FIRE 后需回落到 REARM 才重新武装。"""

    def __init__(self, dead_s: float) -> None:
        self.base_dead = dead_s
        self._last = -1e9
        self._armed = True
        self._pending = 0.0
        self._peak_at = 0.0
        self._confirm = 0

    def dead_time(self, bpm: float) -> float:
        period = 60.0 / bpm if bpm and bpm > 0 else 0.5
        return min(self.base_dead, DEAD_FRACTION * period / 4.0)

    def fired_at(self) -> float:
        """上一次点火对应的峰值时刻（用于把事件时间戳前移到起音点）。"""
        return self._last if self._last > -1e8 else 0.0

    def update(self, score: float, now: float, bpm: float = 0.0) -> float:
        """返回点火时的强度（0 表示本帧不点火）。"""
        score = float(score)
        if not self._armed:
            if score <= REARM:
                self._armed = True
            return 0.0
        if now - self._last < self.dead_time(bpm):
            return 0.0
        if score > self._pending:          # 仍在上升：只记峰（并记住峰值时刻）
            self._pending = score
            self._peak_at = now
            self._confirm = 0
            return 0.0
        self._confirm += 1
        if self._confirm < PEAK_CONFIRM:
            return 0.0
        peak, self._pending, self._confirm = self._pending, 0.0, 0
        if peak >= FIRE:
            self._last, self._armed = now, False
            return peak
        return 0.0
