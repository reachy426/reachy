"""motion/dsp_factory.py — 按 DRUM_ENGINE 选判定后端（唯一分叉点）。

adtof（默认）→ OnsetEngine：ADTOF ONNX 滑窗四类检测（仅非商业用途权重）
legacy / v2 → motion.audio_dsp.AudioDsp（行为不变，env 可随时回退）
rt          → AudioDsp(engine="rt")：48k 因果 HPSS 双带检测
权重缺失 → 自动退回 v2 并告警，主程序不崩。
"""
from __future__ import annotations

import sys

from config import config
from motion.audio_dsp import BLACKHOLE_BAND, LOW_BAND, AudioDsp
from motion.onset_engine import OnsetEngine

_warned = False


def engine_name() -> str:
    """生效引擎：adtof 权重缺失 → 退回 v2（只警告一次）。"""
    global _warned
    mode = (config.drum_engine or "v2").strip().lower()
    if mode != "adtof":
        return mode
    from motion.adtof.stream import find_onnx

    if find_onnx() is not None:
        return "adtof"
    if not _warned:
        _warned = True
        print("[ONSET] 找不到 ADTOF ONNX 权重（ADTOF_ONNX 或 ~/.reachy-mini/models/"
              "adtof_framernn_w206.onnx）→ 自动回退 DRUM_ENGINE=v2", file=sys.stderr)
    return "v2"


def make_dsp(low_band: tuple[float, float] | None = None, *, rate: int = 16000):
    """返回与 AudioDsp 鸭子类型一致的判定器（feed/snapshot/set_genre/configure）。"""
    mode = engine_name()
    band = low_band or (BLACKHOLE_BAND if config.music_audio_device else LOW_BAND)
    if mode == "adtof":
        return OnsetEngine(rate)
    return AudioDsp(band, rate=rate, engine=mode)


__all__ = ["BLACKHOLE_BAND", "LOW_BAND", "engine_name", "make_dsp"]
