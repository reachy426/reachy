"""motion/drum_events.py — L5 事件总线数据结构（与运动完全解耦）。"""
from __future__ import annotations

from dataclasses import dataclass, field

DRUMS = ("kick", "snare", "tom", "hat")


@dataclass(frozen=True)
class DrumEvent:
    t: float
    drum_class: str
    velocity: float
    confidence: float
    beat_phase: float = 0.0


@dataclass(frozen=True)
class Features:
    """兼容旧接口的帧特征快照：drums 已点火，值为 velocity 0–1。"""

    seq: int
    level: float
    low_flux: float
    tension: float
    paused: bool
    snare: float = 0.0
    kick: float = 0.0
    hat: float = 0.0
    tom: float = 0.0
    events: tuple[DrumEvent, ...] = field(default_factory=tuple)

    def velocity(self, drum: str) -> float:
        return float(getattr(self, drum, 0.0))
