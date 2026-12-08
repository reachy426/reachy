"""PCM conversion and signal health for the Process Tap reader thread."""

from __future__ import annotations

import time

import numpy as np


class TapSignal:
    def __init__(self, rate: int, channels: int) -> None:
        self.silent_limit = 4 * rate * channels
        self.silent_samples = 0
        self.state = "requesting"

    def push(self, samples: np.ndarray) -> str | None:
        if np.any(np.isfinite(samples) & (np.abs(samples) > 1e-8)):
            self.silent_samples = 0
            state = "streaming"
        else:
            self.silent_samples += samples.size
            if self.silent_samples < self.silent_limit:
                return None
            state = "silent"
        if state == self.state:
            return None
        self.state = state
        return state


class StreamConverter:
    """原生格式 float32 交错 PCM → 16kHz 单声道 480 帧，喂给 AudioDsp。

    sink 非空时把「原采样率单声道」整块转交实时检测器。
    """

    def __init__(self, dsp, rate: int = 48000, channels: int = 2,
                 target: int = 16000, frame: int = 480, sink=None) -> None:
        self.dsp = dsp
        self.step = max(1e-6, rate / target)
        self.channels = max(1, channels)
        self.frame = frame
        self.sink = sink
        self.pos = 0.0
        self._buf = np.zeros(0, dtype=np.float32)
        self._out = np.zeros(0, dtype=np.float32)
        self.signal = TapSignal(rate, self.channels)

    def push(self, raw: bytes) -> str | None:
        data = np.frombuffer(raw, dtype="<f4")
        usable = data.size - data.size % self.channels
        if usable <= 0:
            return None
        status = self.signal.push(data[:usable])
        mono = data[:usable].reshape(-1, self.channels).mean(axis=1).astype(np.float32)
        if self.sink is not None:      # 原采样率直通实时检测器，不重采样
            self.sink(mono)
        self._buf = np.concatenate((self._buf, mono))
        out: list[float] = []
        while self.pos + 1 < self._buf.size:
            index = int(self.pos)
            frac = self.pos - index
            out.append(self._buf[index] * (1 - frac) + self._buf[index + 1] * frac)
            self.pos += self.step
        consumed = min(int(self.pos), max(0, self._buf.size - 1))
        self._buf = self._buf[consumed:]
        self.pos -= consumed
        if out:
            self._out = np.concatenate((self._out, np.asarray(out, dtype=np.float32)))
            while self._out.size >= self.frame:  # 只发整 480 样本帧
                chunk, self._out = self._out[:self.frame], self._out[self.frame:]
                self.dsp.feed(chunk, time.monotonic())
        return status
