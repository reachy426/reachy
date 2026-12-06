"""motion/beat_math.py — 节拍纯函数：安全下标、BPM 折叠、主副歌张力映射。"""

from __future__ import annotations

import numpy as np

MIN_BPM, MAX_BPM = 65.0, 160.0
ENERGY_VERSE, ENERGY_CHORUS = 0.4, 1.0


def at(array: np.ndarray, index: float) -> float:
    """任意插值下标钳到 [0, len-1]，任何缓冲长度都不越界。"""
    if array.size == 0:
        return 0.0
    return float(array[max(0, min(array.size - 1, round(index)))])


def fold_bpm(bpm: float | None) -> float | None:
    """×2 / ÷2 折叠进 [65,160]；无解返回 None。"""
    if not bpm or bpm <= 0:
        return None
    value = float(bpm)
    for _ in range(4):
        if value > MAX_BPM:
            value /= 2.0
        elif value < MIN_BPM:
            value *= 2.0
        else:
            return value
    return None


def energy_gain(tension: float) -> float:
    """15s AGC 张力 → 0.4（主歌）~1.0（副歌）宏观缩放。"""
    level = min(1.0, max(0.0, float(tension) / 1.2))
    return ENERGY_VERSE + (ENERGY_CHORUS - ENERGY_VERSE) * level
