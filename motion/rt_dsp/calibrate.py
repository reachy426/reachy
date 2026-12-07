"""motion/rt_dsp/calibrate.py — P1 每曲频段自校准（无需任何流派标签）。

开场累计打击乐谱（HPSS 之后的 X_P）的平均谱，找：
  - 30–140 Hz 的主峰 → kick 带中心（现代流行 kick 常在 45–70 Hz，固定 40–110 会偏）；
  - 1.5–8 kHz 的能量重心 → 响弦带中心。
只在偏移超过阈值时改一次，改完不再动（避免切歌中途抖动）。
"""
from __future__ import annotations

import numpy as np

from motion.rt_dsp.config import OnsetConfig

KICK_SEARCH = (30.0, 140.0)
WIRE_SEARCH = (1500.0, 8000.0)
KICK_WIDTH = 1.6      # 带边界 = 中心 / KICK_WIDTH … 中心 × KICK_WIDTH
WIRE_WIDTH = 1.9


class BandCalibrator:
    def __init__(self, cfg: OnsetConfig) -> None:
        self.cfg = cfg
        self._acc = np.zeros(cfg.n_bins, dtype=np.float64)
        self._frames = 0
        self.done = not cfg.autocal
        self.applied: dict[str, tuple[float, float]] = {}

    def _bins(self, band: tuple[float, float]) -> slice:
        return self.cfg.band_bins(band)

    def observe(self, perc: np.ndarray) -> bool:
        """累计一帧；达到校准窗且频段明显偏移时返回 True（此时应 retune 后端）。"""
        if self.done:
            return False
        self._acc += perc
        self._frames += 1
        if self._frames < self.cfg.calib_frames:
            return False
        self.done = True
        spec = self._acc / self._frames
        if float(spec.sum()) <= 0.0:          # 全程静音：保持默认频段
            return False
        changed = False
        step = self.cfg.rate / self.cfg.n_fft
        lo, hi = self._bins(KICK_SEARCH).start, self._bins(KICK_SEARCH).stop
        if hi > lo + 1 and float(spec[: self.cfg.band_bins(self.cfg.kick_band).stop].sum()) > 0.0:
            centre = (lo + int(np.argmax(spec[lo:hi]))) * step
            band = (max(KICK_SEARCH[0], centre / KICK_WIDTH),
                    min(KICK_SEARCH[1], centre * KICK_WIDTH))
            if self._off(self.cfg.kick_band, band):
                self.cfg.kick_band, self.applied["kick_band"] = band, band
                changed = True
        lo, hi = self._bins(WIRE_SEARCH).start, self._bins(WIRE_SEARCH).stop
        energy = spec[lo:hi]
        if hi > lo and float(energy.sum()) > 0.0:
            centre = float((np.arange(lo, hi) * energy).sum() / energy.sum()) * step
            band = (max(WIRE_SEARCH[0], centre / WIRE_WIDTH),
                    min(WIRE_SEARCH[1], centre * WIRE_WIDTH))
            if self._off(self.cfg.wire_band, band):
                self.cfg.wire_band, self.applied["wire_band"] = band, band
                changed = True
        return changed

    @staticmethod
    def _off(old: tuple[float, float], new: tuple[float, float]) -> bool:
        centre_old = (old[0] + old[1]) / 2.0
        centre_new = (new[0] + new[1]) / 2.0
        return abs(centre_new - centre_old) / max(1.0, centre_old) > 0.12

    def summary(self) -> str:
        if not self.applied:
            return "未校准（频段=默认）"
        return "；".join(f"{k} {lo:.0f}–{hi:.0f}Hz" for k, (lo, hi) in self.applied.items())
