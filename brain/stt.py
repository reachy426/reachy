"""16 kHz speech transcription with selectable CPU Whisper or MLX Whisper."""
from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module

import numpy as np

from brain.hallucination import strip_hallucinations
from brain.stt_whisper import STT as WhisperSTT
from brain.stt_whisper import _join_segments, _prepare_audio
from config import config

ENGINES = ("mlx_whisper", "whisper")
# Keep MLX model, streams and cache maintenance on one thread across turns.
_MLX_WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mlx-stt")


class STT:
    def __init__(self, model_size: str = "small", device: str = "cpu", compute_type: str = "int8",
                 *, engine: str | None = None, mlx_model: str | None = None) -> None:
        self.engine = config.stt_engine if engine is None else engine
        if self.engine not in ENGINES:
            raise ValueError(f"STT_ENGINE must be one of {', '.join(ENGINES)}; got {self.engine!r}")
        self.mlx_model = mlx_model or config.stt_mlx_model
        self._whisper = WhisperSTT(model_size, device, compute_type) if self.engine == "whisper" else None
        self.last_language_rejected = False
        self.last_emotion = None

    async def transcribe(self, audio: np.ndarray, language: str | None = None) -> str:
        self.last_language_rejected = False
        self.last_emotion = None  # Neither Whisper backend provides emotion metadata.
        if language == "auto":
            language = None
        if self._whisper is not None:
            text = await self._whisper.transcribe(audio, language)
            self.last_language_rejected = self._whisper.last_language_rejected
            return text
        x = _prepare_audio(audio)
        if x is None:
            return ""
        result = await asyncio.get_running_loop().run_in_executor(_MLX_WORKER, _decode_mlx, x,
                                                                   self.mlx_model, language)
        # MLX exposes the detected language, not its confidence; hints are not detections.
        self.last_language_rejected = (language is None and x.size > 19_200
                                       and result.get("language") in {"ja", "ko"})
        if self.last_language_rejected:
            return ""
        if "segments" in result:
            return _join_segments(result["segments"])
        return strip_hallucinations(result["text"])


def _decode_mlx(audio: np.ndarray, model: str, language: str | None) -> dict:
    try:
        mx = import_module("mlx.core")
        mlx_whisper = import_module("mlx_whisper")
    except ImportError as exc:
        raise RuntimeError("MLX STT dependencies unavailable; see docs/ROADMAP.md") from exc
    try:
        return mlx_whisper.transcribe(audio, path_or_hf_repo=model, language=language,
                                      task="transcribe", temperature=0.0,
                                      condition_on_previous_text=False, without_timestamps=True)
    finally:
        try:
            mx.clear_cache()
        except Exception:
            logging.getLogger(__name__).exception("MLX STT cache clear failed")
