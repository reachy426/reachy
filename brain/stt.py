"""brain/stt.py — faster-whisper 语音转写（线程内执行，避免阻塞事件循环）。"""

from __future__ import annotations

import asyncio

import numpy as np
from faster_whisper import WhisperModel

from brain.hallucination import strip_hallucinations

MIN_SAMPLES = 1600  # 最短有效语音 0.1s
ALLOWED_LANGUAGES = {"zh", "en", "ja"}  # 语种白名单
MIN_LANG_PROB = 0.65                     # 语种识别最低置信度
_MIN_LOGPROB = -1.0                      # 低于此值视为解码失败（与 faster-whisper 默认一致）
_MAX_COMPRESSION = 2.4                   # 高于此值视为重复循环


class STT:
    """加载一次模型，多次转写。传 numpy 数组绕开 av.decode_audio 兼容问题。"""

    def __init__(self, model_size: str = "small", device: str = "cpu", compute_type: str = "int8") -> None:
        self._model = WhisperModel(model_size, device=device, compute_type=compute_type)

    async def transcribe(self, audio: np.ndarray, language: str | None = None) -> str:
        """转写音频：白名单(zh/en/ja)外或低置信度强制回退中文，并丢掉字幕幻觉。"""
        x = np.asarray(audio, dtype=np.float32)
        if x.ndim > 1:
            x = x.mean(axis=1)  # 多声道取均值
        if x.size < MIN_SAMPLES:
            return ""
        peak = float(np.abs(x).max()) if x.size else 0.0
        if peak > 1.0:
            x = x / peak  # 峰值归一化，防 XMOS DSP 过载削波
        text, info = await self._transcribe(x, language)
        if info.language not in ALLOWED_LANGUAGES or info.language_probability < MIN_LANG_PROB:
            text, _ = await self._transcribe(x, "zh")
        return text

    def _run(self, x: np.ndarray, language: str | None) -> tuple[str, object]:
        """转写 + 过滤在 worker 线程内完成。温度固定 0，禁止回退采样背字幕。"""
        segments, info = self._model.transcribe(
            x,
            language=language,
            temperature=0.0,
            condition_on_previous_text=False,
            vad_filter=False,
            log_prob_threshold=_MIN_LOGPROB,
            compression_ratio_threshold=_MAX_COMPRESSION,
        )
        return _join_segments(segments), info

    async def _transcribe(self, x: np.ndarray, language: str | None) -> tuple[str, object]:
        return await asyncio.to_thread(self._run, x, language)


def _join_segments(segments) -> str:
    """丢掉低置信片段和字幕署名，只留下能送去对话的文本。"""
    parts: list[str] = []
    for seg in segments:
        text = (getattr(seg, "text", "") or "").strip()
        if not text:
            continue
        low = seg.avg_logprob < _MIN_LOGPROB or seg.compression_ratio > _MAX_COMPRESSION
        cleaned = "" if low else strip_hallucinations(text)
        if low:
            print(f"[STT] 丢弃低置信片段：{text}", flush=True)
        elif cleaned != text:
            print(f"[STT] 丢弃字幕幻觉：{text}", flush=True)
        if cleaned:
            parts.append(cleaned)
    return "".join(parts).strip()
