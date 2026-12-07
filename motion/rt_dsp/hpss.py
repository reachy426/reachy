"""motion/rt_dsp/hpss.py — 因果版 HPSS（Stage 1，改编自 FitzGerald 2010）。

只用「当前帧 + 过去 L_t-1 帧」：时间中值得谐波背景 H，频率邻域中值得打击乐 P，
软掩码取纯净打击乐幅度谱。零未来帧，零动态分配（缓冲区全部预分配）。
"""
from __future__ import annotations

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from motion.rt_dsp.config import EPS, OnsetConfig


class CausalHPSS:
    def __init__(self, cfg: OnsetConfig) -> None:
        self.cfg = cfg
        n = cfg.n_bins
        self._hist = np.zeros((cfg.l_time, n), dtype=np.float32)
        self._count = 0
        self._slot = 0
        self._tick = cfg.l_stride - 1   # 抽帧计数；首帧立即入库
        pad = cfg.l_freq // 2
        self._padded = np.zeros(n + 2 * pad, dtype=np.float32)
        self._mask = np.zeros(n, dtype=np.float32)
        self._perc = np.zeros(n, dtype=np.float32)

    def reset(self) -> None:
        self._hist[:] = 0.0
        self._count = 0
        self._slot = 0
        self._tick = self.cfg.l_stride - 1

    def _freq_median(self, mag: np.ndarray) -> np.ndarray:
        """沿频率轴的滑动中值（L_f 个 bin），边缘复制填充。"""
        pad = self.cfg.l_freq // 2
        self._padded[pad:pad + mag.size] = mag
        self._padded[:pad] = mag[0]
        self._padded[pad + mag.size:] = mag[-1]
        window = sliding_window_view(self._padded, self.cfg.l_freq)
        return np.median(window, axis=1)

    def update(self, mag: np.ndarray) -> np.ndarray:
        """输入当前帧幅度谱 |X(t,f)|，返回纯净打击乐谱 X_P(t,f)。"""
        # 抽帧：l_stride 帧才写入一次，用同样多的采样覆盖 l_span 倍时长。
        # 长音贝斯/808 有 100–300ms 的持续期，59ms 窗内中值会被它带跑。
        self._tick += 1
        if self._tick >= self.cfg.l_stride:
            self._tick = 0
            self._hist[self._slot] = mag
            self._slot = (self._slot + 1) % self.cfg.l_time
            self._count = min(self.cfg.l_time, self._count + 1)
        if self._count == 0:                           # 冷启动：还没有可用的历史
            harm = mag
        else:
            rows = (self._hist if self._count == self.cfg.l_time
                    else self._hist[: self._count])
            harm = np.median(rows, axis=0)             # H_t(f)：时间轴中值（覆盖 l_span）
        perc = self._freq_median(mag)                  # P_t(f)：频率轴中值
        p2 = perc * perc
        mask = p2 / (p2 + harm * harm + EPS)           # 软掩码
        np.multiply(mask, mag, out=self._perc)
        return self._perc
