"""brain/tts.py — 统一走 Qwen3-TTS Serena（中英同一人声）。"""

from __future__ import annotations


def make_tts():
    """唯一入口：懒加载 Qwen3 Serena，不读 TTS_ENGINE。"""
    from brain.qwen3_tts import Qwen3TTS
    return Qwen3TTS()
