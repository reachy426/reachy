"""music/presets.py — 六套曲风参数矩阵 + 音乐态安全限位。"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Preset:
    sway_hz: float          # 基底正弦频率（相对节拍的慢摆）
    pitch: float            # 基底点头幅度（度）
    roll: float             # 基底侧倾幅度（度）
    offset: float           # 头部俯仰偏置（度，正=低头）
    low: float              # 低频（鼓点）增益
    mid: float              # 中频（人声/旋律）增益
    high: float             # 高频（镲片）增益
    body_yaw: float         # 机身随拍摆幅（度）
    head_lag: float         # 头部相对机身的滞后追随系数 0~1
    antenna: float          # 天线幅度（度）


PRESETS: dict[str, Preset] = {
    "funk": Preset(0.42, 6.0, 4.0, 1.0, 1.35, 1.00, 0.75, 6.0, 0.60, 12.0),
    "edm": Preset(0.55, 7.0, 3.0, 0.0, 1.60, 0.70, 0.90, 8.0, 0.45, 14.0),
    "rock": Preset(0.38, 7.0, 5.0, 1.5, 1.20, 1.10, 1.00, 5.0, 0.70, 10.0),
    "hiphop": Preset(0.32, 8.0, 2.5, 2.5, 1.70, 0.80, 0.50, 7.0, 0.55, 9.0),
    "indie": Preset(0.28, 4.5, 3.5, 0.5, 0.90, 1.00, 0.60, 4.0, 0.65, 7.0),
    "ambient": Preset(0.18, 2.5, 2.0, 0.0, 0.50, 0.60, 0.30, 2.0, 0.40, 4.0),
}
DEFAULT_PRESET = "indie"
ORDER = ("funk", "edm", "rock", "hiphop", "indie", "ambient")

# 音乐态专用限位（非音乐态仍是 6°/4°/12°/s）
MUSIC_LIMITS = {"pitch": 20.0, "roll": 20.0, "yaw": 15.0, "rate": 45.0}
NECK_LIMIT = 60.0  # |head_yaw - body_yaw| 线束保护（度）


def clamp_neck(head_yaw: float, body_yaw: float) -> tuple[float, float]:
    """保证头部相对机身的偏航差不超过 60°（线束保护）。"""
    delta = math.degrees(head_yaw) - math.degrees(body_yaw)
    if abs(delta) <= NECK_LIMIT:
        return head_yaw, body_yaw
    fixed = math.radians(math.copysign(NECK_LIMIT, delta))
    return body_yaw + fixed, body_yaw


def next_name(name: str | None) -> str:
    """funk → edm → rock → hiphop → indie → ambient → funk。"""
    current = name if name in ORDER else DEFAULT_PRESET
    return ORDER[(ORDER.index(current) + 1) % len(ORDER)]


def get(name: str | None) -> Preset:
    return PRESETS.get(name or DEFAULT_PRESET, PRESETS[DEFAULT_PRESET])
