"""motion/noise_floor.py — 按曲自校准的逐频段通量地板（流式、只看安静帧）。

为什么需要：MAD 归一化在静音频段会虚高，固定通量地板（0.35/0.30/…）在宽带
伴奏（backing）下拦不住噪声，在极静段落又会误杀。这里在曲目开头的低能量帧上
估计各频段本底通量，取高分位再夹到合理区间，得到「这首歌自己的地板」。

安全措施：
* 跳过强起音帧（最大归一化强度 ≥ 0.5）与高能量帧（电平 > 3× 中位电平），
  开局重击不会抬高地板；
* 最少 30 个安静帧才 ready，最多 300 帧（3s）强制收敛；
* 地板按 [MIN_FLOOR, MAX_FLOOR] 钳位；未 ready 前用默认地板，早期击打不丢。
"""
from __future__ import annotations

import numpy as np

N_BANDS = 12
WARMUP_MAX = 300        # 3s @100Hz
MIN_QUIET = 30
QUIET_PCT = 90.0
MIN_FLOOR, MAX_FLOOR = 0.20, 1.30
FLOOR_GAIN = 2.2        # 本底 p90 × 增益 = 地板（高于底噪 1 倍多才判起音）
# 金属带(hihat)单独用更低分位：密集 16 分轻拍会污染“安静帧”，p90 会把它抬高
MET_BAND = 10
MET_PCT, MET_GAIN, MET_CAP = 50.0, 1.6, 0.75
SKIP_STRENGTH = 0.5
LEVEL_FACTOR = 3.0
DEFAULT_FLOOR = 0.35


class FluxFloor:
    """逐频段本底通量估计 → 地板（0 上下限已钳位）。"""

    def __init__(self, n_bands: int = N_BANDS) -> None:
        self.n = n_bands
        self._flux: list[tuple[float, ...]] = []
        self._levels: list[float] = []
        self._floors: tuple[float, ...] | None = None

    @property
    def ready(self) -> bool:
        return self._floors is not None

    @property
    def floors(self) -> tuple[float, ...]:
        return self._floors or (DEFAULT_FLOOR,) * self.n

    def reset(self) -> None:
        self._flux.clear()
        self._levels.clear()
        self._floors = None

    def update(self, flux: tuple[float, ...], level: float, strength: float) -> None:
        """喂入每帧；达到样本量后一次性估计并冻结（切歌 reset 后重来）。"""
        if self._floors is not None or len(self._flux) >= WARMUP_MAX:
            return
        self._flux.append(tuple(float(v) for v in flux[: self.n]))
        self._levels.append(float(level))
        if max((strength, 0.0)) >= SKIP_STRENGTH:
            return  # 强起音帧不参与本底估计
        if len(self._levels) < MIN_QUIET:
            return
        median = float(np.median(self._levels)) or 1e-9
        quiet = [row for row, lv in zip(self._flux, self._levels)
                 if lv <= LEVEL_FACTOR * median]
        if len(quiet) < MIN_QUIET:
            return
        arr = np.asarray(quiet, dtype=np.float64)
        pct = np.percentile(arr, QUIET_PCT, axis=0)
        met = np.percentile(arr[:, MET_BAND], MET_PCT) if arr.shape[0] else 0.0
        floors = []
        for index, value in enumerate(pct):
            if index == MET_BAND:
                floors.append(float(min(MET_CAP, max(MIN_FLOOR, MET_GAIN * met))))
            else:
                floors.append(float(min(MAX_FLOOR, max(MIN_FLOOR, FLOOR_GAIN * value))))
        self._floors = tuple(floors)
