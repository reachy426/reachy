"""motion/audio_dsp.py — 16 kHz 四频段鼓组瞬态（纯 numpy，无额外依赖）。

n_fft=1024。kick 60–120 / tom 150–300 / snare 1.8–4.5 kHz / hihat 5.0–7.8 kHz。
每段用正半波（能量 − 慢基线）归一化到 0–1，并丢掉非主频段，滤掉持续铺底。
low_flux 仍是底鼓频谱通量包络，供 BPM 自相关，刻度不改成 0–1。
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

import numpy as np

SAMPLE_RATE = 16000
FFT_SIZE = 1024
ATTACK, RELEASE = 0.65, 0.12
AGC_MAX = 512
LOW_BAND = (80.0, 350.0)       # 兼容：麦克风低频桶（鼓组切分不再跟它走）
BLACKHOLE_BAND = (60.0, 150.0)
DRUMS = {
    "kick": (60.0, 120.0),
    "tom": (150.0, 300.0),
    "snare": (1800.0, 4500.0),
    "hihat": (5000.0, 7800.0),
}
BASE_A = 0.02
RATIO, SPAN = 1.55, 1.4
SHARE = 0.72
SILENT_FLOOR = 0.004
PAUSE_SEC = 1.5


@dataclass(frozen=True)
class Features:
    seq: int
    level: float
    low_flux: float
    tension: float
    paused: bool
    snare: float = 0.0
    kick: float = 0.0
    hat: float = 0.0
    tom: float = 0.0


def _bins(lo: float, hi: float) -> tuple[int, int]:
    step = SAMPLE_RATE / FFT_SIZE
    return max(1, int(lo / step)), min(FFT_SIZE // 2, max(2, math.ceil(hi / step)))


class _Band:
    def __init__(self, lo: float, hi: float) -> None:
        self.bins = _bins(lo, hi)
        self.base = 0.0
        self.env = 0.0
        self.flux = 0.0

    def energy(self, power: np.ndarray) -> float:
        return float(power[self.bins[0]:self.bins[1]].sum())

    def flux_env(self, mag: np.ndarray, prev: np.ndarray) -> float:
        sl = slice(*self.bins)
        flux = float(np.maximum(0.0, mag[sl] - prev[sl]).sum())
        alpha = ATTACK if flux > self.flux else RELEASE
        self.flux += alpha * (flux - self.flux)
        return self.flux

    def hit(self, energy: float, level: float, dominant: bool) -> float:
        base = self.base
        ratio = energy / max(1e-6, base)
        self.base += BASE_A * (energy - self.base)
        raw = 0.0
        if dominant and level >= SILENT_FLOOR and energy > base and ratio > RATIO:
            raw = min(1.0, (ratio - RATIO) / SPAN)
        alpha = ATTACK if raw > self.env else RELEASE
        self.env += alpha * (raw - self.env)
        return self.env if self.env > 1e-4 else 0.0


class AudioDsp:
    def __init__(self, low_band: tuple[float, float] = LOW_BAND) -> None:
        self._window = np.hanning(FFT_SIZE)[: int(SAMPLE_RATE * 0.03)].copy()
        self.low_band = low_band
        self._bands = {name: _Band(*span) for name, span in DRUMS.items()}
        self._prev = np.zeros(FFT_SIZE // 2 + 1)
        self._seq = 0
        self._agc: deque[float] = deque(maxlen=AGC_MAX)
        self._last_loud = 0.0
        self._last = Features(0, 0.0, 0.0, 1.0, True)

    def feed(self, frame: np.ndarray, now: float) -> Features:
        """消费一帧 PCM float32。主线程只做 numpy，无 I/O。"""
        self._seq += 1
        signal = np.asarray(frame, dtype=np.float32).ravel()
        if signal.size == 0:
            return self._last
        level = float(np.sqrt(np.mean(np.square(signal))))
        n = min(signal.size, self._window.size)
        windowed = signal[-n:] * self._window[-n:]
        mag = np.abs(np.fft.rfft(windowed, n=FFT_SIZE))
        power = mag * mag
        energies = {name: band.energy(power) for name, band in self._bands.items()}
        peak = max(energies.values())
        hits = {
            name: band.hit(energies[name], level, peak > 1e-12 and energies[name] >= SHARE * peak)
            for name, band in self._bands.items()
        }
        low_flux = self._bands["kick"].flux_env(mag, self._prev)
        self._prev = mag
        self._agc.append(level)
        reference = float(np.percentile(np.asarray(self._agc), 90)) if self._agc else 0.0
        tension = min(2.0, level / max(SILENT_FLOOR, reference))
        if level >= SILENT_FLOOR:
            self._last_loud = now
        self._last = Features(
            self._seq, level, low_flux, tension, (now - self._last_loud) >= PAUSE_SEC,
            hits["snare"], hits["kick"], hits["hihat"], hits["tom"])
        return self._last

    def configure(self, low_band: tuple[float, float]) -> None:
        """保留调用点。鼓组频段固定，不再随音源改桶。"""
        self.low_band = low_band

    def snapshot(self) -> Features:
        return self._last
