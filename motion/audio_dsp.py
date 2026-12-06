"""motion/audio_dsp.py — 三频段频谱通量 + 15s AGC（纯 numpy，无额外依赖）。

按帧输入（16kHz、480 采样）：汉宁窗 + 1024 点 rfft → 低频段(60–150Hz)
半波整流频谱通量 → 非对称 EMA 包络（快攻 0.65 / 慢放 0.12）。15s 滑动窗
给出相对张力（AGC），摆脱绝对音量阈值；同时给真静音判定。
每帧带自增 seq，供上层按帧去重，避免 50Hz 控制循环重复消费同一帧。
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

import numpy as np

SAMPLE_RATE = 16000
FFT_SIZE = 1024
ATTACK, RELEASE = 0.65, 0.12
AGC_SEC = 15.0
AGC_MAX = 512
LOW_BAND = (80.0, 350.0)   # 默认走 Reachy 小麦克风：拓宽低频桶
BLACKHOLE_BAND = (60.0, 150.0)  # BlackHole 44.1k 独立采音：聚焦底鼓
MID_BAND = (250.0, 2000.0)
HIGH_BAND = (2000.0, 6000.0)
MID_SNARE = (180.0, 2500.0)  # 军鼓主体，公开鼓转录的中频桶
KICK_BAND = (38.0, 110.0)     # 底鼓基频：排除贝斯/人声低频，减少误触发
HAT_BAND = (6000.0, 7900.0)  # 16k 下的踩镲
SNARE_ATTACK, SNARE_RELEASE = 0.55, 0.10
SNARE_BASELINE = 0.02         # 慢基线时间常数（≈1.5s）
SNARE_RATIO_BASE = 1.6        # 快/慢超过该倍数才算突刺
KICK_RATIO_BASE = 1.5         # 底鼓用基频桶，基线更稳，门槛略低
LOW_SHARE = (0.25, 0.45)      # 低频占比软门限：低于 0.25 不算底鼓，0.45 全开
HIGH_SHARE = (0.45, 0.60)     # 中高占比软门限：人声 M 占比高，因此不会被当军鼓
HIT_SPAN = 1.4                # 比值→强度：BASE+SPAN 即满量程
ENERGY_GATE = 1.2             # 频段能量至少比慢基线高 20%：稳态人声/单帧咔哒被挡
SILENT_FLOOR = 0.004          # 绝对静音底线（与音箱音量无关的“真静音”）
PAUSE_SEC = 1.5               # 静音超过该时长视为暂停（不是退出）


@dataclass(frozen=True)
class Features:
    seq: int
    level: float
    low_flux: float
    tension: float
    paused: bool
    snare: float = 0.0          # 军鼓瞬态强度 0–1（高频突刺 vs 慢基线）
    kick: float = 0.0           # 底鼓瞬态强度 0–1（低频突刺 vs 慢基线）
    hat: float = 0.0            # 踩镲瞬态 0–1（>6kHz）


def _band_bins(lo: float, hi: float) -> tuple[int, int]:
    step = SAMPLE_RATE / FFT_SIZE
    return max(1, int(lo / step)), max(2, int(hi / step) + 1)


_LOW = _band_bins(*LOW_BAND)
_MID = _band_bins(*MID_BAND)
_HIGH = _band_bins(*HIGH_BAND)
_HAT = _band_bins(*HAT_BAND)
_KICK = _band_bins(*KICK_BAND)


class AudioDsp:
    def __init__(self, low_band: tuple[float, float] = LOW_BAND) -> None:
        self._window = np.hanning(FFT_SIZE)[: int(SAMPLE_RATE * 0.03)].copy()
        self.low_band = low_band
        self._low = _band_bins(*low_band)
        self._prev = np.zeros(FFT_SIZE // 2 + 1)
        self._env = 0.0
        self._snare_env = 0.0
        self._snare_base = 0.0
        self._kick_env = 0.0
        self._kick_base = 0.0
        self._hat_env = 0.0
        self._hat_base = 0.0
        self._low_eng = self._low_base = 0.0
        self._high_eng = self._high_base = 0.0
        self._seq = 0
        self._agc: deque[float] = deque(maxlen=AGC_MAX)
        self._last_loud = 0.0
        self._last = Features(0, 0.0, 0.0, 1.0, True)

    def feed(self, frame: np.ndarray, now: float) -> Features:
        """消费一帧 PCM float32 → 最新特征（seq 自增，可去重）。"""
        self._seq += 1
        signal = np.asarray(frame, dtype=np.float32).ravel()
        if signal.size == 0:
            return self._last
        level = float(np.sqrt(np.mean(np.square(signal))))
        n = min(signal.size, self._window.size)
        windowed = signal[-n:] * self._window[-n:]
        spectrum = np.abs(np.fft.rfft(windowed, n=FFT_SIZE))
        flux = float(np.maximum(0.0, spectrum[self._low[0]:self._low[1]] - self._prev[self._low[0]:self._low[1]]).sum())
        high = float(np.maximum(0.0, spectrum[_HIGH[0]:_HIGH[1]] - self._prev[_HIGH[0]:_HIGH[1]]).sum())
        mid = float(np.maximum(0.0, spectrum[_MID[0]:_MID[1]] - self._prev[_MID[0]:_MID[1]]).sum())
        hat_flux = float(np.maximum(0.0, spectrum[_HAT[0]:_HAT[1]] - self._prev[_HAT[0]:_HAT[1]]).sum())
        kick_flux = float(np.maximum(0.0, spectrum[_KICK[0]:_KICK[1]] - self._prev[_KICK[0]:_KICK[1]]).sum())
        self._prev = spectrum
        alpha = ATTACK if flux > self._env else RELEASE
        self._env += alpha * (flux - self._env)
        total = flux + mid + high + hat_flux + kick_flux + 1e-9
        share_low = kick_flux / total
        share_high = (high + hat_flux) / total
        # 软门限：把人声（M 主导）与底鼓（L 主导）从对方通道里剔掉
        low_gate = min(1.0, max(0.0, (share_low - LOW_SHARE[0]) / (LOW_SHARE[1] - LOW_SHARE[0])))
        high_gate = min(1.0, max(0.0, (share_high - HIGH_SHARE[0]) / (HIGH_SHARE[1] - HIGH_SHARE[0])))
        snare_raw = math.sqrt(max(0.0, high) * max(0.0, mid + hat_flux)) * high_gate
        snare_alpha = SNARE_ATTACK if snare_raw > self._snare_env else SNARE_RELEASE
        self._snare_env += snare_alpha * (snare_raw - self._snare_env)
        self._snare_base += SNARE_BASELINE * (self._snare_env - self._snare_base)
        ratio = self._snare_env / max(1e-6, self._snare_base)
        low_eng = float(spectrum[_KICK[0]:_KICK[1]].sum())
        high_eng = float(spectrum[_HIGH[0]:_HIGH[1]].sum())
        self._low_eng += ATTACK * (low_eng - self._low_eng)
        self._high_eng += ATTACK * (high_eng - self._high_eng)
        self._low_base += SNARE_BASELINE * (self._low_eng - self._low_base)
        self._high_base += SNARE_BASELINE * (self._high_eng - self._high_base)
        low_ok = self._low_eng >= ENERGY_GATE * max(1e-6, self._low_base)
        high_ok = self._high_eng >= ENERGY_GATE * max(1e-6, self._high_base)
        snare = 0.0
        if level >= SILENT_FLOOR and ratio > SNARE_RATIO_BASE and high_ok:
            snare = min(1.0, (ratio - SNARE_RATIO_BASE) / HIT_SPAN)
        kick_signal = kick_flux * low_gate
        kick_alpha = ATTACK if kick_signal > self._kick_env else RELEASE
        self._kick_env += kick_alpha * (kick_signal - self._kick_env)
        self._kick_base += SNARE_BASELINE * (self._kick_env - self._kick_base)
        kick_ratio = self._kick_env / max(1e-6, self._kick_base)
        kick = 0.0
        if level >= SILENT_FLOOR and kick_ratio > KICK_RATIO_BASE and low_ok:
            kick = min(1.0, (kick_ratio - KICK_RATIO_BASE) / HIT_SPAN)
        hat_signal = hat_flux * high_gate
        hat_alpha = SNARE_ATTACK if hat_signal > self._hat_env else SNARE_RELEASE
        self._hat_env += hat_alpha * (hat_signal - self._hat_env)
        self._hat_base += SNARE_BASELINE * (self._hat_env - self._hat_base)
        hat_ratio = self._hat_env / max(1e-6, self._hat_base)
        hat = 0.0
        if level >= SILENT_FLOOR and hat_ratio > SNARE_RATIO_BASE and high_ok:
            hat = min(1.0, (hat_ratio - SNARE_RATIO_BASE) / HIT_SPAN)
        self._agc.append(level)
        reference = float(np.percentile(np.asarray(self._agc), 90)) if self._agc else 0.0
        tension = min(2.0, level / max(SILENT_FLOOR, reference))
        if level >= SILENT_FLOOR:
            self._last_loud = now
        self._last = Features(self._seq, level, self._env, tension,
                              (now - self._last_loud) >= PAUSE_SEC, snare, kick, hat)
        return self._last

    def configure(self, low_band: tuple[float, float]) -> None:
        """切换到无损/黑孔音源时改低频桶（60–150Hz）。"""
        self.low_band = low_band
        self._low = _band_bins(*low_band)

    def snapshot(self) -> Features:
        return self._last


def band_energy(spectrum: np.ndarray, band: tuple[int, int]) -> float:
    """测试/调试用：取某频段能量。"""
    return float(spectrum[band[0]:band[1]].sum())


BANDS = {"low": _LOW, "mid": _MID, "high": _HIGH}


def bpm_from_lag(lag_sec: float) -> float:
    return 60.0 / max(1e-6, lag_sec)


def hz_label(bpm: float) -> str:
    return f"{bpm:.0f} BPM" if math.isfinite(bpm) else "n/a"
