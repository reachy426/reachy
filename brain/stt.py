"""16 kHz speech transcription with selectable CPU Whisper or MLX Whisper."""
from __future__ import annotations

import asyncio
import json
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from pathlib import Path

import numpy as np

from brain.hallucination import strip_hallucinations
from brain.stt_whisper import STT as WhisperSTT
from brain.stt_whisper import _join_segments, _prepare_audio
from config import config

ENGINES = ("sensevoice", "mlx_whisper", "whisper")
# Keep MLX model, streams and cache maintenance on one thread across turns.
_MLX_WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mlx-stt")

_DEFAULT_REPO = "mlx-community/whisper-large-v3-turbo-q4"
_LOCAL_TURBO = Path.home() / "reachy-mini-cli/models/whisper-large-v3-turbo"


def _select_model(model: str) -> str:
    if model != _DEFAULT_REPO or not any((_LOCAL_TURBO / f).is_file() for f in ("weights.safetensors", "weights.npz")):
        return model
    try:
        metadata = json.loads((_LOCAL_TURBO / "config.json").read_text(encoding="utf-8"))
        if metadata.get("quantization", {}).get("bits") == 4:
            return str(_LOCAL_TURBO)
    except (OSError, ValueError, AttributeError):
        pass  # Partial or incompatible local snapshot: use the known q4 repo via the HF cache.
    return model


class STT:
    def __init__(self, model_size: str = "small", device: str = "cpu", compute_type: str = "int8",
                 *, engine: str | None = None, mlx_model: str | None = None) -> None:
        self.engine = config.stt_engine if engine is None else engine
        if self.engine not in ENGINES:
            raise ValueError(f"STT_ENGINE must be one of {', '.join(ENGINES)}; got {self.engine!r}")
        self.mlx_model = _select_model(mlx_model or config.stt_mlx_model)
        self._whisper = WhisperSTT(model_size, device, compute_type, initial_prompt=self._prompt()) if self.engine == "whisper" else None
        self._retry: WhisperSTT | None = None
        self._retry_unavailable = False
        self._sense = None
        self.last_language_rejected = False
        self.last_emotion = None

    async def warmup(self) -> None:
        if self.engine == "mlx_whisper":
            await asyncio.get_running_loop().run_in_executor(
                _MLX_WORKER, _decode_mlx, np.zeros(16_000, dtype=np.float32), self.mlx_model, "zh")
        elif self.engine == "sensevoice" and self._sense is None:
            from brain.stt_sensevoice import SenseVoiceSTT

            self._sense = await asyncio.to_thread(SenseVoiceSTT)

    @staticmethod
    def _prompt() -> str | None:
        return os.getenv("STT_INITIAL_PROMPT", config.stt_initial_prompt).strip() or None

    async def _recheck(self, audio: np.ndarray, language: str | None) -> str:
        if self._retry_unavailable or os.getenv("STT_RECHECK") != "1" or not 7200 <= audio.shape[0] <= 128000:
            return ""
        try:
            if self._retry is None:
                self._retry = await asyncio.to_thread(WhisperSTT, cached_only=True, initial_prompt=self._prompt())
            text = await self._retry.transcribe(audio, language)
            self.last_language_rejected = self._retry.last_language_rejected
            return text
        except Exception as exc:  # noqa: BLE001 — optional cache recheck must not stop listening.
            self._retry_unavailable = True
            logging.getLogger(__name__).warning("Whisper cache recheck unavailable (%s)", type(exc).__name__)
            return ""

    async def transcribe(self, audio: np.ndarray, language: str | None = None) -> str:
        self.last_language_rejected = False
        self.last_emotion = None
        if language == "auto":
            language = None
        if self.engine == "sensevoice":
            if self._sense is None:
                from brain.stt_sensevoice import SenseVoiceSTT
                self._sense = SenseVoiceSTT()
            text = await self._sense.transcribe(audio, language)
            self.last_emotion = self._sense.last_emotion
            self.last_language_rejected = self._sense.last_language_rejected
            return text if text or self.last_language_rejected else await self._recheck(audio, language)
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
        prompt = STT._prompt()
        return mlx_whisper.transcribe(audio, path_or_hf_repo=model, language=language,
                                      task="transcribe", temperature=0.0, initial_prompt=prompt,
                                      condition_on_previous_text=False, no_speech_threshold=0.6,
                                      without_timestamps=True)
    finally:
        try:
            mx.clear_cache()
        except Exception:
            logging.getLogger(__name__).exception("MLX STT cache clear failed")
