"""brain/vad.py — webrtcvad 语音活动检测（帧级，~0ms）+ 能量门限。"""

from __future__ import annotations

import numpy as np
import webrtcvad

from robot.audio import SAMPLE_RATE


class VAD:
    """对 30ms 单声道 16k 浮点帧做语音判定。

    - mode 0~3 越大越严格（默认 3，抑制环境噪声误触发）。
    - energy_threshold：帧 RMS 低于此值直接判为静音（本麦克风安静底噪 RMS≈0.011）。
    """

    def __init__(self, mode: int = 3, energy_threshold: float = 0.02) -> None:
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
