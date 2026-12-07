"""scripts/drum_eval_backends.py — 评测用的两个判定后端适配器（v2 / rt）。

统一输出 (class, 秒, velocity) 三元组，让 scripts/eval_drums.py 用同一套
±30ms 匹配口径比较两个引擎。rt 引擎是 48 kHz 设计，这里把 16 kHz 分轨混音
线性升采样到 48 kHz 后跑它自己的真实配置（不做任何为评测定制的改动）。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from motion.drums import DrumEngine

RATE16 = 16000
FRAME16 = 160
RT_RATE = 48000
RT_BLOCK = 512
RT_CLASSES = ("kick", "snare")


def detect_v2(pcm: np.ndarray, *, bpm: float = 120.0, genre: str = "pop") -> list[tuple]:
    """spectral → onsets → classify（现有默认引擎）。"""
    engine = DrumEngine(RATE16)
    engine.set_genre(genre)
    engine.bpm = bpm
    fps = RATE16 / FRAME16
    hits: list[tuple] = []
    for i in range(pcm.size // FRAME16):
        feats = engine.feed(pcm[i * FRAME16:(i + 1) * FRAME16], i / fps)
        for event in feats.events:
            hits.append((event.drum_class, event.t, event.velocity))
    return hits


def _upsample(pcm: np.ndarray, src: int, dst: int) -> np.ndarray:
    if src == dst:
        return pcm.astype(np.float32)
    count = max(1, round(pcm.size * dst / src))
    return np.interp(np.arange(count) * (src / dst), np.arange(pcm.size), pcm).astype(np.float32)


def detect_rt(pcm: np.ndarray, *, rate: int = RATE16, config=None) -> list[tuple]:
    """DRUM_ENGINE=rt 的因果检测器（48 kHz / hop 256 / 因果 HPSS）。"""
    from motion.rt_dsp import KickSnareDetector, OnsetConfig

    cfg = config or OnsetConfig()
    audio = _upsample(pcm, rate, RT_RATE) if rate != cfg.rate else pcm.astype(np.float32)
    detector = KickSnareDetector(cfg)
    hits: list[tuple] = []
    for start in range(0, audio.size, RT_BLOCK):
        for event in detector.feed(audio[start:start + RT_BLOCK]):
            hits.append((event.kind, event.timestamp_ms / 1000.0, event.velocity))
    return hits


_ADTOF = None      # (model, processor) 懒加载单例，权重在外部 checkout 里


def detect_adtof(pcm: np.ndarray, *, rate: int = RATE16) -> list[tuple]:
    """ADTOF 预训练 Frame_RNN 离线整轨（44.1kHz / 10ms 帧 / BiGRU）。"""
    global _ADTOF
    import adtof_support as AD  # scripts/ 目录内，依赖外部权重，延迟导入

    if _ADTOF is None:
        _ADTOF = AD.load_model()
    model, processor = _ADTOF
    audio = _upsample(pcm, rate, AD.SR) if rate != AD.SR else pcm.astype(np.float32)
    peaks = AD.pick_peaks(AD.activations(model, AD.features(audio, processor)))
    return [(name, t, 1.0) for name, times in peaks.items()
            if name in ("kick", "snare", "tom", "hat") for t in times]


def run(engine: str, pcm: np.ndarray, *, rate: int = RATE16, bpm: float = 120.0,
        genre: str = "pop") -> tuple[list[tuple], tuple[str, ...]]:
    """返回 (hits, 该引擎支持的鼓件类别)。"""
    if engine == "rt":
        return detect_rt(pcm, rate=rate), RT_CLASSES
    if engine == "adtof":
        return detect_adtof(pcm, rate=rate), ("kick", "snare", "tom", "hat")
    return detect_v2(pcm, bpm=bpm, genre=genre), ("kick", "snare", "tom", "hat")
