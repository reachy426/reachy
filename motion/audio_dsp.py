"""motion/audio_dsp.py — 16 kHz 双窗四频段鼓组瞬态（纯 numpy，无额外依赖）。

低频 kick 60–110 / tom 120–250 用 1024 点保分辨率；高频 snare 响弦 2.2–4.5k /
hihat 4.8–7.8k 用半帧重叠的两个 256 点短窗（16ms）抓极快起音。每段维护自己的
慢基线与峰值，独立归一化到 0–1，弱频段（踩镲）不会被强频段抹零，同拍可同时触发。
kick 需 2.0–3.5k 锤头共现，snare 需 160–260 鼓腔支撑 + 响弦 + 高频谱平坦度，
木吉他高频扫弦因缺低中频而不算军鼓。四通道过峰点火：只有起音峰值帧输出 0–1
脉冲，随后 75ms 死区屏蔽拖尾。low_flux 仍是底鼓通量包络（供 BPM）。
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
TOM = (120.0, 250.0)
SNARE_SHELL, SNARE_WIRE = (160.0, 260.0), (2200.0, 4500.0)
HIHAT = (4800.0, 7800.0)
BASE_A, BASE_EPS = 0.02, 1e-6          # 慢基线 ≈1.5s / 绝对下限
RATIO_CAP = 6.0                        # 基线未稳时钳住突刺比，避免峰值被拉爆
RISE_MIN = 0.35                        # 帧间增长率门槛：稳态长音不点火
PEAK_DECAY = 0.98                      # 各频段自适应峰值衰减（≈1.5s）
FLAT = (0.05, 0.16)                    # 高频谱平坦度软门限（滤谐波扫弦）
SHELL_MIN = 0.35                       # 军鼓必须有的鼓腔支撑
DEAD_SEC, FIRE, REARM = 0.075, 0.30, 0.45  # 死区 / 峰值门槛 / 回武装比例
# 独立瞬态门限：tom / hihat 放宽，保证反拍加花与踩镲稳定出脉冲
TH = {"kick": 1.55, "hammer": 1.35, "tom": 1.25,
      "shell": 1.45, "wire": 1.30, "hat": 1.20}
# 最小能量占比（同窗分组内）：只挡稳态长音的泄漏，不做主频段互斥；
# hihat 不受占比限制——16 kHz 下 4.8–7.8k 本就弱，靠自身基线与峰值归一化
SHARE = {"kick": 0.10, "tom": 0.20, "shell": 0.04,
         "hammer": 0.02, "wire": 0.03}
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


class _Band:
    """单频段：慢基线 → 突刺比，独立峰值归一化到 0–1。"""

    def __init__(self, lo: float, hi: float, n_fft: int, thr: float) -> None:
        self.sl = slice(*_bins(lo, hi, n_fft))
        self.thr = thr
        self.base = self.energy = self.prev_energy = 0.0
        self.flux = self.rise = self.peak = 0.0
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
            return 0.0
        ratio = min(RATIO_CAP, energy / self.base)
        self.base += BASE_A * (energy - self.base)
        raw = max(0.0, ratio - self.thr) if self.rise >= RISE_MIN else 0.0
        self.peak = max(raw, self.peak * PEAK_DECAY)      # 各频段自有峰值
        return min(1.0, raw / self.peak) if self.peak > 1e-9 else 0.0

    def shared(self, name: str, group: float) -> bool:
        return self.energy >= SHARE.get(name, 0.0) * group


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


class AudioDsp:
    def __init__(self, low_band: tuple[float, float] = LOW_BAND) -> None:
        self._low_win = np.hanning(LOW_N)[:LOW_WIN].copy()
        self._high_win = np.hanning(HIGH_N)
        self.low_band = low_band
        self._kick = _Band(*KICK, LOW_N, TH["kick"])
        self._tom = _Band(*TOM, LOW_N, TH["tom"])
        self._shell = _Band(*SNARE_SHELL, LOW_N, TH["shell"])
        self._hammer = _Band(*KICK_HAMMER, HIGH_N, TH["hammer"])
        self._wire = _Band(*SNARE_WIRE, HIGH_N, TH["wire"])
        self._hat = _Band(*HIHAT, HIGH_N, TH["hat"])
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
        band = {name: b.update(mag if n_fft == LOW_N else high, low_p if n_fft == LOW_N else high_p)
                for name, b, n_fft in (("kick", self._kick, LOW_N), ("tom", self._tom, LOW_N),
                                       ("shell", self._shell, LOW_N),
                                       ("hammer", self._hammer, HIGH_N),
                                       ("wire", self._wire, HIGH_N), ("hat", self._hat, HIGH_N))}
        self._flux += (ATTACK if self._kick.flux > self._flux else RELEASE) * (
            self._kick.flux - self._flux)
        low_g = self._kick.energy + self._tom.energy + self._shell.energy + 1e-9
        high_g = self._hammer.energy + self._wire.energy + self._hat.energy + 1e-9
        kick = snare = tom = hat = 0.0
        if level >= SILENT_FLOOR:
            if self._kick.shared("kick", low_g) and self._hammer.shared("hammer", high_g):
                kick = math.sqrt(band["kick"] * band["hammer"])       # 低频 + 锤头
            if self._shell.shared("shell", low_g) and self._wire.shared("wire", high_g):
                flat = _flatness(high_p[self._wire.sl])
                gate = min(1.0, max(0.0, (flat - FLAT[0]) / (FLAT[1] - FLAT[0])))
                shell_gate = min(1.0, band["shell"] / SHELL_MIN)       # 必须有鼓腔支撑
                snare = math.sqrt(band["shell"] * band["wire"]) * gate * shell_gate
            if self._tom.shared("tom", low_g):
                tom = band["tom"]
            if self._hat.shared("hat", high_g):
                hat = band["hat"]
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
