"""motion/audio_dsp.py — 16 kHz 双窗四频段鼓组瞬态（纯 numpy，无额外依赖）。

低频 kick 60–110 / tom 150–300 用 1024 点保分辨率；高频 snare 2.2–4.8k /
hihat 5.0–7.8k 用半帧重叠的两个 256 点短窗（16ms）抓极快起音。kick 需
2.0–3.5k 锤头共现，snare 需 160–260 鼓腔 + 响弦 + 高频谱平坦度；稳态长音
帧间增长率趋 0 且占比低，因此不点火。四通道过峰点火：只有起音峰值帧输出
0–1 脉冲，随后 75ms 死区屏蔽拖尾。low_flux 仍是底鼓通量包络（供 BPM）。
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

import numpy as np

SAMPLE_RATE = 16000
LOW_N, HIGH_N = 1024, 256
LOW_WIN = int(SAMPLE_RATE * 0.03)      # 480 采样 = 30ms
AGC_MAX = 512
ATTACK, RELEASE = 0.65, 0.12           # 仅 low_flux 用
LOW_BAND = (80.0, 350.0)               # 兼容旧构造参数
BLACKHOLE_BAND = (60.0, 150.0)
KICK, KICK_HAMMER = (60.0, 110.0), (2000.0, 3500.0)
TOM = (150.0, 300.0)
SNARE_SHELL, SNARE_WIRE = (160.0, 260.0), (2200.0, 4800.0)
HIHAT = (5000.0, 7800.0)
BASE_A, BASE_EPS = 0.02, 1e-6          # 慢基线 ≈1.5s / 绝对下限
RATIO, SPAN, RISE_MIN = 1.55, 1.4, 0.35   # 突刺比 → 0–1 / 增长率门槛
FLAT = (0.10, 0.28)                    # 高频谱平坦度软门限
DEAD_SEC, FIRE, REARM = 0.075, 0.30, 0.45  # 死区 / 峰值门槛 / 回武装比例
# 频段最小占比（同窗分组内）：稳态长音只泄漏几个百分点，靠占比挡掉
SHARE = {"kick": 0.10, "tom": 0.20, "shell": 0.05,
         "hammer": 0.05, "wire": 0.05, "hat": 0.10}
SILENT_FLOOR, PAUSE_SEC = 0.004, 1.5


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


def _bins(lo: float, hi: float, n_fft: int) -> tuple[int, int]:
    step = SAMPLE_RATE / n_fft
    return max(1, int(lo / step)), min(n_fft // 2, max(2, math.ceil(hi / step)))


def _norm(ratio: float) -> float:
    return min(1.0, max(0.0, (ratio - RATIO) / SPAN))


class _Band:
    """单频段：能量 / 慢基线 → 突刺比，帧间增长 → 起音强度。"""

    def __init__(self, lo: float, hi: float, n_fft: int) -> None:
        self.sl = slice(*_bins(lo, hi, n_fft))
        self.base = self.energy = self.prev_energy = 0.0
        self.flux = self.rise = 0.0
        self._prev: np.ndarray | None = None

    def update(self, mag: np.ndarray, power: np.ndarray) -> float:
        cur, p = mag[self.sl], power[self.sl]
        energy = float(p.sum())
        self.energy = energy
        self.flux = 0.0 if self._prev is None else float(
            np.maximum(0.0, cur - self._prev).sum())
        self._prev = cur.copy()
        # 帧间增长率：稳态长音 ≈0，起音瞬间接近 1
        self.rise = min(1.0, max(0.0, energy / max(BASE_EPS, self.prev_energy) - 1.0))
        self.prev_energy = energy
        if self.base <= 0.0:                    # 首帧取基线，其后才判突刺
            self.base = max(energy, BASE_EPS)
            return 1.0
        ratio = energy / self.base
        self.base += BASE_A * (energy - self.base)
        return ratio


class _Peak:
    """上升沿局部峰值点火：仅峰值帧给脉冲，死区 + 回落 45% 才重新武装。"""

    def __init__(self) -> None:
        self.at, self.peak, self.last = -1e9, 0.0, 0.0
        self.armed = True

    def fire(self, value: float, now: float) -> float:
        if not self.armed:
            if value <= self.last * REARM:
                self.peak, self.armed = 0.0, True
            return 0.0
        if now - self.at < DEAD_SEC:             # 死区：拖尾全部归 0
            self.peak = 0.0
            return 0.0
        if value > self.peak:                    # 仍在爬升：只记峰
            self.peak = value
            return 0.0
        out = self.peak if self.peak >= FIRE else 0.0
        if out:
            self.at, self.last, self.armed, self.peak = now, out, False, 0.0
        else:
            self.peak = value
        return out


def _flatness(power: np.ndarray) -> float:
    """几何均值/算术均值：窄带谐波趋 0，噪声型瞬态偏高。"""
    mean = float(power.mean()) if power.size else 0.0
    return 0.0 if mean <= 1e-12 else float(np.exp(np.log(power + 1e-12).mean()) / mean)


def _hit(name: str, ratio: float, band: _Band, group: float) -> bool:
    return (ratio > RATIO and band.rise >= RISE_MIN
            and band.energy >= SHARE[name] * group)


class AudioDsp:
    def __init__(self, low_band: tuple[float, float] = LOW_BAND) -> None:
        self._low_win = np.hanning(LOW_N)[:LOW_WIN].copy()
        self._high_win = np.hanning(HIGH_N)
        self.low_band = low_band
        self._kick, self._tom = _Band(*KICK, LOW_N), _Band(*TOM, LOW_N)
        self._shell = _Band(*SNARE_SHELL, LOW_N)
        self._hammer, self._wire = _Band(*KICK_HAMMER, HIGH_N), _Band(*SNARE_WIRE, HIGH_N)
        self._hat = _Band(*HIHAT, HIGH_N)
        self._kick_peak, self._tom_peak = _Peak(), _Peak()
        self._snare_peak, self._hat_peak = _Peak(), _Peak()
        self._flux = 0.0
        self._seq = 0
        self._agc: deque[float] = deque(maxlen=AGC_MAX)
        self._last_loud = 0.0
        self._last = Features(0, 0.0, 0.0, 1.0, True)

    def feed(self, frame: np.ndarray, now: float) -> Features:
        """消费一帧 PCM float32。主线程只跑两路 rfft，无 I/O。"""
        self._seq += 1
        signal = np.asarray(frame, dtype=np.float32).ravel()
        if signal.size == 0:
            return self._last
        level = float(np.sqrt(np.mean(np.square(signal))))
        n = min(signal.size, LOW_WIN)
        mag = np.abs(np.fft.rfft(signal[-n:] * self._low_win[-n:], n=LOW_N))
        # 半帧重叠双短窗：起音落在帧首或帧尾都抓得到
        high = np.maximum(np.abs(np.fft.rfft(signal[:HIGH_N] * self._high_win, n=HIGH_N)),
                          np.abs(np.fft.rfft(signal[-HIGH_N:] * self._high_win, n=HIGH_N)))
        low_p, high_p = mag * mag, high * high
        r_kick = self._kick.update(mag, low_p)
        r_tom = self._tom.update(mag, low_p)
        r_shell = self._shell.update(mag, low_p)
        r_hammer = self._hammer.update(high, high_p)
        r_wire = self._wire.update(high, high_p)
        r_hat = self._hat.update(high, high_p)
        self._flux += (ATTACK if self._kick.flux > self._flux else RELEASE) * (
            self._kick.flux - self._flux)
        low_g = self._kick.energy + self._tom.energy + self._shell.energy + 1e-9
        high_g = self._hammer.energy + self._wire.energy + self._hat.energy + 1e-9
        kick = snare = tom = hat = 0.0
        if level >= SILENT_FLOOR:
            if _hit("kick", r_kick, self._kick, low_g) and _hit(
                    "hammer", r_hammer, self._hammer, high_g):
                kick = _norm(math.sqrt(r_kick * r_hammer))
            if _hit("shell", r_shell, self._shell, low_g) and _hit(
                    "wire", r_wire, self._wire, high_g):
                flat = _flatness(high_p[self._wire.sl])
                gate = min(1.0, max(0.0, (flat - FLAT[0]) / (FLAT[1] - FLAT[0])))
                snare = _norm(math.sqrt(r_shell * r_wire)) * gate
            if _hit("tom", r_tom, self._tom, low_g):
                tom = _norm(r_tom)
            if _hit("hat", r_hat, self._hat, high_g):
                hat = _norm(r_hat)
        self._agc.append(level)
        reference = float(np.percentile(np.asarray(self._agc), 90)) if self._agc else 0.0
        tension = min(2.0, level / max(SILENT_FLOOR, reference))
        if level >= SILENT_FLOOR:
            self._last_loud = now
        self._last = Features(
            self._seq, level, self._flux, tension, (now - self._last_loud) >= PAUSE_SEC,
            self._snare_peak.fire(snare, now), self._kick_peak.fire(kick, now),
            self._hat_peak.fire(hat, now), self._tom_peak.fire(tom, now))
        return self._last

    def configure(self, low_band: tuple[float, float]) -> None:
        """保留调用点。鼓组频段固定，不再随音源改桶。"""
        self.low_band = low_band

    def snapshot(self) -> Features:
        return self._last
