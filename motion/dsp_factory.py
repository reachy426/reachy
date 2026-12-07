"""motion/dsp_factory.py — 按 DRUM_ENGINE 选判定后端（唯一分叉点）。

legacy / v2 → motion.audio_dsp.AudioDsp（默认，行为不变）
rt          → AudioDsp(engine="rt")：48k 因果 HPSS 双带检测
adtof       → OnsetEngine：ADTOF ONNX 滑窗四类检测（仅非商业用途权重）
"""
from __future__ import annotations

from config import config
from motion.audio_dsp import BLACKHOLE_BAND, LOW_BAND, AudioDsp
from motion.onset_engine import OnsetEngine


def engine_name() -> str:
    return (config.drum_engine or "v2").strip().lower()


def make_dsp(low_band: tuple[float, float] | None = None, *, rate: int = 16000):
    """返回与 AudioDsp 鸭子类型一致的判定器（feed/snapshot/set_genre/configure）。"""
    mode = engine_name()
    band = low_band or (BLACKHOLE_BAND if config.music_audio_device else LOW_BAND)
    if mode == "adtof":
        return OnsetEngine(rate)
    return AudioDsp(band, rate=rate, engine=mode)


__all__ = ["BLACKHOLE_BAND", "LOW_BAND", "engine_name", "make_dsp"]
