"""motion/spectral.py — L1/L2：多分辨率 STFT + 12 维通用鼓件特征库。

10ms 帧移：低频长窗（16k: 1024 / 48k: 2048）算 F1–F7，高频短窗（16k: 256 /
48k: 512）算 F8–F12。所有通道先做对数压缩 ln(1 + γ|X|) 再取正半波帧差，
另出 3 个声学标量：高频频谱平坦度、通鼓偏向、高频衰减率。

只做物理量，不做判定：门限与分类在 onsets.py / drum_classify.py。
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

import numpy as np

GAMMA = 10.0          # 对数压缩系数
SLOW_A = 1.0 / 150.0  # 稳态能量 EMA（≈1.5s @100Hz）
DECAY_LAG = 4         # 40ms = 4 帧，用于高频衰减率
FLAT_BAND = (2200.0, 7900.0)
LOW_FLAT = (130.0, 480.0)

# 顺序即 F1..F12；第 3 列 True = 低频长窗
BANDS = (
    ("sub", 25.0, 60.0, True), ("kick_body", 60.0, 145.0, True),
    ("low_tom", 85.0, 175.0, True), ("mid_tom", 155.0, 300.0, True),
    ("high_tom", 260.0, 480.0, True), ("snare_body", 130.0, 340.0, True),
    ("drum_res", 350.0, 1000.0, True), ("attack_mid", 1000.0, 2200.0, False),
    ("kick_click", 2200.0, 4500.0, False), ("snare_snap", 2200.0, 6200.0, False),
    ("metallic", 4800.0, 7900.0, False), ("high_air", 10000.0, 16000.0, False),
)
N_BANDS = len(BANDS)
IDX = {name: i for i, (name, *_) in enumerate(BANDS)}


@dataclass(frozen=True)
class Frame:
    seq: int
    level: float
    flux: tuple[float, ...]      # 12 维未归一化正半波通量
    sustain: tuple[float, ...]   # 12 维稳态超出 dB 0..12（长音/拖尾监测）
    sfm_hi: float                # 高频平坦度 0..1（噪声型鼓 vs 谐波型人声）
    decay_hi: float              # metallic 当前 / 40ms 前，>1 = 还在涨
    tom_bias: float              # >0 偏低通鼓，<0 偏高通鼓
    sfm_low: float = 0.0         # 低中频(130–480Hz)平坦度：tom 调性低、snare 噪声高
    share: tuple[float, ...] = ()  # 12 维绝对能量占比（和≈1），分类证据
    energy: tuple[float, ...] = ()  # 12 维 PSD 绝对能量（力度用，未做任何归一）
    seq_len: int = N_BANDS

    def band(self, name: str) -> float:
        return self.flux[IDX[name]]


def _bins(lo: float, hi: float, n_fft: int, rate: int) -> tuple[int, int]:
    step = rate / n_fft
    return max(1, int(lo / step)), min(n_fft // 2, max(2, math.ceil(hi / step)))


def _sfm(power: np.ndarray) -> float:
    mean = float(power.mean())
    if mean <= 1e-12:
        return 0.0
    return float(np.exp(np.log(power + 1e-12).mean()) / mean)


class SpectralBank:
    """双窗 STFT 特征：一批频段只算两路 rfft。"""

    def __init__(self, rate: int = 16000) -> None:
        self.rate = int(rate)
        self.hop = max(1, self.rate // 100)
        wide = self.rate >= 32000
        self.n_long = 2048 if wide else 1024
        self.n_short = 512 if wide else 256
        self._long_win = np.hanning(self.n_long)
        self._short_win = np.hanning(self.n_short)
        self._long = [_bins(lo, hi, self.n_long, self.rate) for _, lo, hi, lg in BANDS if lg]
        self._short = [_bins(lo, hi, self.n_short, self.rate) for _, lo, hi, lg in BANDS if not lg]
        self._air_off = not wide or self.n_short // 2 < _bins(*FLAT_BAND, self.n_short, self.rate)[1]
        self._flat = _bins(*FLAT_BAND, self.n_short, self.rate)
        self._flat_low = _bins(*LOW_FLAT, self.n_long, self.rate)
        self._prev_long: np.ndarray | None = None
        self._prev_short: np.ndarray | None = None
        self._slow = np.full(N_BANDS, 1e-9)
        self._seq = 0
        self._metallic: deque[float] = deque(maxlen=DECAY_LAG + 1)

    def reset(self) -> None:
        self._prev_long = self._prev_short = None
        self._slow[:] = 1e-9
        self._metallic.clear()

    def _flux(self, cur: np.ndarray, prev: np.ndarray | None, sl: slice) -> float:
        if prev is None or cur[sl].size == 0:
            return 0.0
        diff = np.maximum(0.0, cur[sl] - prev[sl])
        return float(diff.mean()) if diff.size else 0.0

    def update(self, frame: np.ndarray) -> Frame:
        self._seq += 1
        x = np.asarray(frame, dtype=np.float32).ravel()
        if x.size == 0:
            return self._empty()
        level = float(np.sqrt(np.mean(np.square(x))))
        long_sig = x[-min(x.size, self.n_long):]
        mag = np.abs(np.fft.rfft(long_sig * self._long_win[-long_sig.size:], n=self.n_long))
        short_sig = x[-min(x.size, self.n_short):]
        mag_s = np.abs(np.fft.rfft(short_sig * self._short_win[-short_sig.size:], n=self.n_short))
        log_long = np.log1p(GAMMA * mag)
        log_short = np.log1p(GAMMA * mag_s)
        # PSD 归一（除以窗能量）：两种窗长的能量占比才可比
        long_norm = float((self._long_win[-long_sig.size:] ** 2).sum()) or 1.0
        short_norm = float((self._short_win[-short_sig.size:] ** 2).sum()) or 1.0
        power_long = mag * mag / long_norm
        power_short = mag_s * mag_s / short_norm
        flux = np.zeros(N_BANDS)
        sustain = np.zeros(N_BANDS)
        energy_vec = np.zeros(N_BANDS)
        for i, (lo, hi, long_win) in enumerate(
                [(b[1], b[2], b[3]) for b in BANDS]):
            bins = (_bins(lo, hi, self.n_long, self.rate) if long_win
                    else _bins(lo, hi, self.n_short, self.rate))
            if bins[1] <= bins[0]:      # 该采样率下频段不存在（如 16k 的 F12）
                self._slow[i] = 1e-9
                continue
            sl = slice(*bins)
            if long_win:
                flux[i] = self._flux(log_long, self._prev_long, sl)
                energy = float(power_long[sl].sum())
            else:
                flux[i] = self._flux(log_short, self._prev_short, sl)
                energy = float(power_short[sl].sum())
            energy_vec[i] = energy
            if self._slow[i] <= 1e-8:      # 首帧/冷启动：直接用当前能量当基线
                self._slow[i] = max(energy, 1e-9)
            self._slow[i] += SLOW_A * (energy - self._slow[i])
            db = 10.0 * math.log10(max(1e-12, energy) / max(1e-12, self._slow[i]))
            sustain[i] = min(40.0, max(0.0, db))
        if self._air_off:  # 16kHz：F12 不存在，证据并入 F11
            flux[IDX["metallic"]] += flux[IDX["high_air"]]
            flux[IDX["high_air"]] = 0.0
        self._prev_long, self._prev_short = log_long, log_short
        met_bins = _bins(*BANDS[IDX["metallic"]][1:3], self.n_short, self.rate)
        metallic = float(power_short[slice(*met_bins)].sum()) if met_bins[1] > met_bins[0] else 0.0
        self._metallic.append(metallic)
        base = self._metallic[0] if len(self._metallic) > DECAY_LAG else metallic
        decay = metallic / max(1e-9, base) if base > 0 else 0.0
        sfm = _sfm(power_short[slice(*self._flat)]) if self._flat[1] > self._flat[0] else 0.0
        sfm_low = _sfm(power_long[slice(*self._flat_low)]) if self._flat_low[1] > self._flat_low[0] else 0.0
        low = float(power_long[slice(*_bins(*BANDS[2][1:3], self.n_long, self.rate))].sum())
        high = float(power_long[slice(*_bins(*BANDS[4][1:3], self.n_long, self.rate))].sum())
        tom_bias = (low - high) / max(1e-9, low + high)
        total = float(energy_vec.sum()) + 1e-12
        share = tuple(float(v) / total for v in energy_vec)
        return Frame(self._seq, level, tuple(flux), tuple(sustain), sfm, decay,
                     tom_bias, sfm_low, share, tuple(float(v) for v in energy_vec))

    def _empty(self) -> Frame:
        zeros = (0.0,) * N_BANDS
        return Frame(self._seq, 0.0, zeros, zeros, 0.0, 0.0, 0.0, 0.0, zeros, zeros)
