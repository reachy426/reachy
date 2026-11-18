"""robot/echo.py — 轻量自适应 NLMS 回声消除。

机器人播音时，把输出给扬声器的 PCM 作为参考信号喂入滤波器；麦克风采集回调里
逐帧从输入中自适应减去机器人的播音回声，全双工场景下保留用户正常音量的插话。
"""

from __future__ import annotations

import numpy as np


class NLMS:
    """归一化最小均方(NLMS)回声消除。

    feed(chunk)：Speaker 输出时喂入参考信号（播放线程调用）。
    cancel(mic)：麦克风采集回调里逐帧滤波，返回回声抵消后的信号。
    tap=回声路径抽头数；delay=扬声器→麦克风延迟（采样点），可按实机校准。
    """

    def __init__(self, tap: int = 256, mu: float = 0.08, delay: int = 480) -> None:
        self.tap = tap
        self.mu = mu
        self.delay = delay
        self.w = np.zeros(tap, dtype=np.float32)
        self._arange = np.arange(tap)
        self._ref = np.zeros(delay + tap + 8192, dtype=np.float32)
        self._head = self._ref.size - 1
        self._n = self._ref.size

    def feed(self, chunk: np.ndarray) -> None:
        """追加播音参考样本到环形缓冲（与 cancel 并发读安全）。"""
        n = chunk.size
        if n == 0:
            return
        if n >= self._n:
            self._ref[:] = chunk[-self._n:]
            self._head = self._n - 1
            return
        idx = (self._head + np.arange(1, n + 1)) % self._n
        self._ref[idx] = chunk
        self._head = (self._head + n) % self._n

    def cancel(self, mic: np.ndarray) -> np.ndarray:
        """从麦克风帧中减去估计回声，返回抵消后信号。"""
        n = mic.size
        out = np.empty(n, dtype=np.float32)
        base = (self._head - self.delay - n + 1) % self._n  # 本帧首个 mic 样本对应的参考位置
        for i in range(n):
            pos = (base + i - self._arange) % self._n
            x = self._ref[pos]
            y = float(self.w @ x)
            e = float(mic[i]) - y
            out[i] = e
            self.w += self.mu * e * x / (float(x @ x) + 1e-6)
        return out
