"""brain/stt.py — faster-whisper 语音转写（线程内执行，避免阻塞事件循环）。"""

from __future__ import annotations

import asyncio

import numpy as np
from faster_whisper import WhisperModel

MIN_SAMPLES = 1600  # 最短有效语音 0.1s


class STT:
    """加载一次模型，多次转写。传 numpy 数组绕开 av.decode_audio 兼容问题。"""

    def __init__(self, model_size: str = "small", device: str = "cpu", compute_type: str = "int8") -> None:
        self._model = WhisperModel(model_size, device=device, compute_type=compute_type)

    async def transcribe(self, audio: np.ndarray, language: str | None = None) -> str:
        """转写音频，language=None 自动检测语种（中/英/日）。"""
        x = np.asarray(audio, dtype=np.float32)
        if x.ndim > 1:
            x = x.mean(axis=1)  # 多声道取均值
        if x.size < MIN_SAMPLES:
            return ""
        peak = float(np.abs(x).max()) if x.size else 0.0
        if peak > 1.0:
            x = x / peak  # 峰值归一化，防 XMOS DSP 过载削波
        segments, _info = await asyncio.to_thread(
            self._model.transcribe,
            x,
            language=language,
        )
        return "".join(s.text for s in segments).strip()
