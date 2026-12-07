"""motion/rt_dsp — 超低延迟纯因果 Kick/Snare 瞬时检测引擎。

对外三件事：OnsetConfig（全部参数）、KickSnareDetector（任意块 PCM → OnsetEvent）、
RtOnsetFeed（采集线程 → 无锁环 → DSP 线程）。
"""
from __future__ import annotations

from motion.rt_dsp.backend import ActivationBackend, SubbandFluxBackend
from motion.rt_dsp.capture import RtOnsetFeed
from motion.rt_dsp.config import OnsetConfig
from motion.rt_dsp.detector import KickSnareDetector
from motion.rt_dsp.events import OnsetEvent
from motion.rt_dsp.ring import RingBuffer

__all__ = [
    "ActivationBackend", "KickSnareDetector", "OnsetConfig", "OnsetEvent",
    "RingBuffer", "RtOnsetFeed", "SubbandFluxBackend",
]
