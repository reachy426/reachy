"""Select and preflight one synthesis backend for the normal voice pipeline."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from config import tts_model_path

LOCAL_TTS = "local"
FISH_MODELS = ("drama-3", "s3-pro-free")
SEED_TTS = "seed-tts-3.0"
TTS_BACKENDS = (LOCAL_TTS, *FISH_MODELS, SEED_TTS)
_VOICE_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


class TTSConfigurationError(RuntimeError):
    """The selected backend is not configured."""


class TTSServiceError(RuntimeError):
    """Safe-to-display synthesis failure; the interaction can continue."""


def _backend() -> str:
    backend = os.environ.get("TTS_BACKEND", "").strip() or LOCAL_TTS
    if backend not in TTS_BACKENDS:
        raise TTSConfigurationError("TTS_BACKEND 不是受支持的 TTS 引擎")
    return backend


def valid_voice_id(value: str) -> bool:
    return _VOICE_ID.fullmatch(value) is not None


def _cloud_credentials(backend: str) -> tuple[str, str]:
    prefix = "FISH_AUDIO" if backend in FISH_MODELS else "SEED_TTS"
    key_name, voice_name = f"{prefix}_API_KEY", f"{prefix}_VOICE_ID"
    key = os.environ.get(key_name, "").strip()
    voice = os.environ.get(voice_name, "").strip()
    if not key or any(not "!" <= char <= "~" for char in key):
        raise TTSConfigurationError(f"请在「密钥」保存 {key_name}，然后重启后端")
    if not valid_voice_id(voice):
        raise TTSConfigurationError(f"请填写 {voice_name}（音色 ID，不是网址），然后重启后端")
    return key, voice


def preflight_tts() -> None:
    backend = _backend()
    if backend != LOCAL_TTS:
        _cloud_credentials(backend)
    else:
        _preflight_local()


def _preflight_local() -> None:
    model = Path(tts_model_path())
    try:
        with (model / "config.json").open(encoding="utf-8") as handle:
            if not isinstance(json.load(handle), dict):
                raise TypeError("config.json is not an object")
    except (OSError, ValueError, TypeError) as exc:
        raise TTSConfigurationError(
            f"TTS 权重不可用：{model / 'config.json'}。"
            "请将 TTS_MODEL_SIZE 与 TTS_MODEL_DIR 设置为已安装的同一套权重（如 0.6b），或补齐当前权重。"
        ) from exc


def make_tts():
    backend = _backend()
    if backend != LOCAL_TTS:
        from brain.cloud_tts import CloudTTS

        return CloudTTS(backend, *_cloud_credentials(backend))
    return make_local_tts()


def make_local_tts():
    _preflight_local()
    from brain.qwen3_tts import Qwen3TTS

    return Qwen3TTS()
