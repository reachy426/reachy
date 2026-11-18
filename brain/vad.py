"""brain/vad.py — webrtcvad 语音活动检测（帧级，~0ms）+ 能量门限。"""

from __future__ import annotations

import time

import numpy as np
import webrtcvad

from robot.audio import SAMPLE_RATE


class VAD:
    """对 30ms 单声道 16k 浮点帧做语音判定。

    - mode 0~3 越大越严格（默认 3，抑制环境噪声误触发）。
    - energy_threshold：帧 RMS 低于此值直接判为静音，默认 0.005（兼顾正常人声与防底噪误触）。
      正式运行请用 calibrate() 按环境底噪动态标定。
    """

    def __init__(self, mode: int = 3, energy_threshold: float = 0.005) -> None:
        if SAMPLE_RATE != 16000:
            raise ValueError(f"webrtcvad 仅支持 8/16/32/48kHz，当前 {SAMPLE_RATE}")
        self._vad = webrtcvad.Vad(mode)
        self.energy_threshold = energy_threshold

    def is_speech(self, frame: np.ndarray) -> bool:
        x = np.asarray(frame, np.float32)
        if float(np.sqrt(np.mean(x * x))) < self.energy_threshold:
            return False
        pcm = (np.clip(frame, -1.0, 1.0) * 32767).astype(np.int16).tobytes()
        return self._vad.is_speech(pcm, SAMPLE_RATE)


async def calibrate(mic, seconds: float = 0.5, floor: float = 0.002, multiplier: float = 2.5) -> VAD:
    """启动时采样环境底噪，动态设定能量门限 = max(floor, multiplier × 底噪均值 RMS)。

    mic 需已 start()（Duck-typed：提供 read(timeout)）。校准期间请保持安静。
    """
    frames = []
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        frame = await mic.read(timeout=0.05)
        if frame is not None:
            frames.append(frame)
    if frames:
        noise_rms = float(np.mean([float(np.sqrt(np.mean(f.astype(np.float32) ** 2))) for f in frames]))
    else:
        noise_rms = 0.0008  # 兜底：极安静底噪
    return VAD(mode=3, energy_threshold=max(floor, multiplier * noise_rms))
