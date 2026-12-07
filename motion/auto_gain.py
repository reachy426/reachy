"""motion/auto_gain.py — 输入侧慢速安全 AGC（只放大、不衰减）。

流程音源音量差异很大（Spotify 30% 走 Process Tap 时 RMS 只有 0.002–0.014，
-24 dB），而噪声地板有硬下限，会把整段音乐判成静音。这里把慢速 RMS 对齐到
目标电平：前 0.3s 快收敛，之后 3s 慢时间常数；静音门内不放大纯底噪；
上限 +32 dB，绝不衰减，避免把本来响的信号再压缩。
"""
from __future__ import annotations

import numpy as np

TAU, TARGET, MAX_GAIN, SILENCE = 3.0, 0.06, 40.0, 0.0015
WARMUP_FRAMES, WARMUP_ALPHA = 30, 0.25


class AutoGain:
    def __init__(self, target: float = TARGET) -> None:
        self.target = target
        self.slow_rms = target
        self.frames = 0
        self.gain = 1.0

    def reset(self) -> None:
        self.slow_rms = self.target
        self.frames = 0
        self.gain = 1.0

    def apply(self, frame: np.ndarray) -> np.ndarray:
        data = np.asarray(frame, dtype=np.float32)
        if data.size == 0:
            return data
        level = float(np.sqrt(np.mean(np.square(data))))
        self.frames += 1
        alpha = WARMUP_ALPHA if self.frames <= WARMUP_FRAMES else 0.01 / TAU
        self.slow_rms += alpha * (level - self.slow_rms)
        gain = 1.0
        if self.slow_rms > SILENCE:
            gain = min(MAX_GAIN, max(1.0, self.target / self.slow_rms))
        self.gain = gain
        return data if gain == 1.0 else data * gain
