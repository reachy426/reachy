"""motion/adtof/features.py — ADTOF 前端特征（44.1 kHz / 10 ms / 84 带对数滤波组）。

与 ADTOF-pytorch 的 AudioProcessor 等价（n_fft 2048 Hann、hop 441、center=True
零填充、三角对数滤波组 12 bands/oct 20 Hz–20 kHz、log10(1+x)），但用纯 numpy
实现，避免把 librosa/numba 拉进实时链。流式友好：内部只保留一帧窗口的尾巴。
"""
from __future__ import annotations

import numpy as np

SR = 44100
FPS = 100
HOP = SR // FPS           # 441
N_FFT = 2048
N_BINS = 84


def _log_frequencies(bands_per_octave: int = 12, fmin: float = 20.0,
                     fmax: float = 20000.0) -> np.ndarray:
    out, factor, freq = [], 2.0 ** (1.0 / bands_per_octave), fmin
    while freq <= fmax * (1.0 + 1e-12):
        out.append(freq)
        freq *= factor
    return np.asarray(out, dtype=float)


def build_filterbank(sample_rate: int = SR, n_fft: int = N_FFT) -> np.ndarray:
    """madmom 式三角滤波组：按频率取最近 bin 并去重，相邻三点构成三角。"""
    freqs = _log_frequencies()
    fft_freqs = np.fft.fftfreq(n_fft, 1.0 / sample_rate)[: n_fft // 2]
    bins, last = [], -1
    for freq in freqs:
        idx = int(np.argmin(np.abs(fft_freqs - freq)))
        if idx > last:                       # unique_bins=True
            bins.append(idx)
            last = idx
    bank = np.zeros((len(bins) - 2, len(fft_freqs)), dtype=np.float32)
    for i in range(len(bins) - 2):
        left, centre, right = int(bins[i]), int(bins[i + 1]), int(bins[i + 2])
        if right - left < 2:
            if 0 <= left < len(fft_freqs):
                bank[i, left] = 1.0
            continue
        if centre > left:
            for b in range(left, centre):
                bank[i, b] = (b - left) / float(centre - left)
        if 0 <= centre < len(fft_freqs):
            bank[i, centre] = 1.0
        if right > centre:
            for b in range(centre + 1, min(right, len(fft_freqs))):
                bank[i, b] = (right - b) / float(right - centre)
    sums = bank.sum(axis=1, keepdims=True)      # 与 ADTOF 一致：每行归一化到 1
    sums[sums == 0] = 1.0
    return (bank / sums).astype(np.float32)


class FeatureExtractor:
    """流式 STFT + 滤波组：push() 任意长度 44.1 kHz 单声道，吐出 (帧数, 84)。"""

    def __init__(self, sample_rate: int = SR, n_fft: int = N_FFT, hop: int = HOP) -> None:
        self.rate, self.n_fft, self.hop = sample_rate, n_fft, hop
        self.half = n_fft // 2
        self.bank = build_filterbank(sample_rate, n_fft)
        self.window = np.hanning(n_fft).astype(np.float32)
        self._buf = np.zeros(0, dtype=np.float32)     # 绝对样本 [base, total)
        self._base = 0
        self._total = 0
        self._next = 0                                # 下一个要产出的帧序号

    def reset(self) -> None:
        self._buf = np.zeros(0, dtype=np.float32)
        self._base = self._total = self._next = 0

    def _segment(self, start: int) -> np.ndarray:
        """取绝对区间 [start, start+n_fft)，越界补零（等价 center=True 的两端）。"""
        seg = np.zeros(self.n_fft, dtype=np.float32)
        lo, hi = max(start, self._base), min(start + self.n_fft, self._total)
        if hi > lo:
            seg[lo - start:hi - start] = self._buf[lo - self._base:hi - self._base]
        return seg

    def push(self, mono: np.ndarray) -> np.ndarray:
        """喂任意长度样本，吐出可算的新帧特征（每帧中心 = index*hop）。"""
        x = np.asarray(mono, dtype=np.float32).ravel()
        if x.size:
            self._buf = np.concatenate((self._buf, x))
            self._total += x.size
        rows: list[np.ndarray] = []
        while self._total >= self._next * self.hop + self.half:
            seg = self._segment(self._next * self.hop - self.half)
            mag = np.abs(np.fft.rfft(seg * self.window))[: self.n_fft // 2]
            rows.append(np.log10(1.0 + (self.bank @ mag.astype(np.float32))))
            self._next += 1
        if rows:                                      # 丢掉不再需要的旧样本
            keep = max(0, self._next * self.hop - self.half)
            if keep > self._base:
                self._buf = self._buf[keep - self._base:]
                self._base = keep
            return np.asarray(rows, dtype=np.float32)
        return np.zeros((0, self.bank.shape[0]), dtype=np.float32)
