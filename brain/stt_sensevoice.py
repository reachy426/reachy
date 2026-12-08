"""Sherpa-ONNX SenseVoiceSmall：转写 + 情绪标签。模型卡许可与 Apache 标注不一致，本分支显式启用。"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path

import numpy as np

from brain.hallucination import strip_hallucinations
from brain.stt_whisper import MIN_SAMPLES, _prepare_audio
from config import config

_EMO = {
    "HAPPY": "happy", "SAD": "sad", "ANGRY": "angry", "NEUTRAL": "neutral",
    "FEARFUL": "fearful", "DISGUSTED": "disgusted", "SURPRISED": "surprised",
}
_DROP_LANG = {"ja", "ko", "yue"}


def parse_result(text: str, emotion: str, lang: str) -> tuple[str, str | None, bool]:
    """情绪字段与正文分开。日语/韩语/粤语丢弃。UNKNOWN 不算情绪。"""
    raw = (emotion or "").strip().strip("<|>")
    code = (lang or "").strip().strip("<|>")
    label = _EMO.get(raw)
    cleaned = strip_hallucinations(text or "")
    blocked = code in _DROP_LANG and not (code == "yue" and os.getenv("STT_KEEP_YUE") == "1")
    return cleaned, label, blocked


class SenseVoiceSTT:
    def __init__(self, model_dir: str | None = None) -> None:
        root = Path(model_dir or config.stt_sensevoice_dir).expanduser()
        model = root / "model.int8.onnx"
        tokens = root / "tokens.txt"
        if not model.is_file() or not tokens.is_file():
            raise FileNotFoundError(f"SenseVoice 模型不完整：{root}")
        import sherpa_onnx

        self._rec = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(model), tokens=str(tokens), num_threads=2,
            use_itn=True, debug=False)
        self.last_emotion: str | None = None
        self.last_language_rejected = False

    def _run(self, audio: np.ndarray) -> tuple[str, str | None, bool]:
        stream = self._rec.create_stream()
        stream.accept_waveform(16000, np.ascontiguousarray(audio, dtype=np.float32))
        self._rec.decode_stream(stream)
        result = stream.result
        return parse_result(result.text, result.emotion, result.lang)

    async def transcribe(self, audio: np.ndarray, language: str | None = None) -> str:
        del language  # SenseVoice 自己判语种
        self.last_emotion = None
        self.last_language_rejected = False
        x = _prepare_audio(audio)
        if x is None or x.size < MIN_SAMPLES:
            return ""
        text, emotion, rejected = await asyncio.to_thread(self._run, x)
        self.last_language_rejected = rejected
        if rejected:
            return ""
        self.last_emotion = emotion
        if emotion:
            print(f"[STT] 情绪 {emotion}", flush=True)
        return text
