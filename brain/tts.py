"""brain/tts.py — 统一走 Qwen3-TTS Serena（中英同一人声）。"""

from __future__ import annotations

import json
from pathlib import Path

from config import tts_model_path


class TTSConfigurationError(RuntimeError):
    """The configured local model cannot be loaded."""


def preflight_tts() -> None:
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
    """唯一入口：懒加载 Qwen3 Serena，不读 TTS_ENGINE。"""
    from brain.qwen3_tts import Qwen3TTS
    return Qwen3TTS()
