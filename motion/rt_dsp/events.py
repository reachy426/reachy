"""motion/rt_dsp/events.py — 检测器对外的轻量结构化事件。"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class OnsetEvent:
    kind: str              # "kick" | "snare"
    timestamp_ms: float    # 峰值帧在音频时间轴上的时刻
    velocity: float        # 0..1 力度
    raw_score: float       # 原始激活值 O[t-1]
    threshold: float       # 触发时的因果动态阈值
    diag: tuple[float, ...] = ()   # 峰值帧的门控诊断（调试台账用）
