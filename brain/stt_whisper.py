"""brain/stt_whisper.py — faster-whisper 语音转写（线程内执行，避免阻塞事件循环）。"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import numpy as np

from brain.hallucination import strip_hallucinations

if TYPE_CHECKING:
    from faster_whisper.transcribe import TranscriptionInfo

MIN_SAMPLES = 1600  # 最短有效语音 0.1s
ALLOWED_LANGUAGES = {"zh", "en"}  # 语种白名单；日语已放弃，不进默认链路
MIN_LANG_PROB = 0.65                     # 语种识别最低置信度
_MAX_COMPRESSION = 2.4                   # 高于此值视为重复循环


class STT:
    """加载一次模型，多次转写。传 numpy 数组绕开 av.decode_audio 兼容问题。"""

    def __init__(self, model_size: str = "small", device: str = "cpu", compute_type: str = "int8",
                 *, cached_only: bool = False, initial_prompt: str | None = None) -> None:
        from faster_whisper import WhisperModel

        self._model = WhisperModel(model_size, device=device, compute_type=compute_type, local_files_only=cached_only)
        self._initial_prompt = initial_prompt

    async def transcribe(self, audio: np.ndarray, language: str | None = None) -> str:
        """转写音频：白名单(zh/en)外的高置信语种直接丢弃，低置信度回退中文，并丢掉字幕幻觉。"""
        self.last_language_rejected = False
        x = _prepare_audio(audio)
        if x is None:
            return ""
        text, info = await self._transcribe(x, language)
        if info.language not in ALLOWED_LANGUAGES and info.language_probability >= MIN_LANG_PROB:
            self.last_language_rejected = True
            return ""  # 明确的其他语种（如日语）：直接丢弃，不硬翻成中文制造乱语
        if info.language not in ALLOWED_LANGUAGES or info.language_probability < MIN_LANG_PROB:
            retry, _ = await self._transcribe(x, "zh")
            if retry:
                text = retry  # 二次转写被滤空时保留第一次的结果，避免说不出话
        return text

    def _run(self, x: np.ndarray, language: str | None) -> tuple[str, TranscriptionInfo]:
        """转写 + 过滤在 worker 线程内完成。温度固定 0，禁止回退采样背字幕。"""
        segments, info = self._model.transcribe(
            x,
            language=language,
            temperature=0.0,
            condition_on_previous_text=False,
            initial_prompt=self._initial_prompt,
            without_timestamps=True,  # 短句不需要时间戳，避免 seek 不前进把倾听线程卡死
            vad_filter=False,
        )
        return _join_segments(list(segments)), info

    async def _transcribe(self, x: np.ndarray, language: str | None) -> tuple[str, TranscriptionInfo]:
        return await asyncio.to_thread(self._run, x, language)


def _prepare_audio(audio: np.ndarray) -> np.ndarray | None:
    x = np.asarray(audio, dtype=np.float32)
    if x.ndim > 1:
        x = x.mean(axis=1)
    if x.size < MIN_SAMPLES:
        return None
    peak = float(np.abs(x).max())
    return x / peak if peak > 1.0 else x


def _join_segments(segments) -> str:
    """丢掉重复循环和字幕署名。logprob 偏低的短句仍保留，否则真实语音会被扔光。"""
    parts: list[str] = []
    for seg in segments:
        if isinstance(seg, dict):
            text, compression = seg.get("text"), seg.get("compression_ratio", 0.0)
        else:
            text, compression = getattr(seg, "text", ""), getattr(seg, "compression_ratio", 0.0)
        if not isinstance(text, str) or not (text := text.strip()):
            continue
        if isinstance(compression, (int, float)) and compression > _MAX_COMPRESSION:
            print(f"[STT] 丢弃重复片段：{text}", flush=True)
            continue
        cleaned = strip_hallucinations(text)
        if cleaned != text:
            print(f"[STT] 丢弃字幕幻觉：{text}", flush=True)
        if cleaned:
            parts.append(cleaned)
    return "".join(parts).strip()
