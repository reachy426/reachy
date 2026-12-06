"""music/presets.py — 六套曲风参数矩阵 + 音乐态安全限位。"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Preset:
    sway_hz: float          # 基底正弦频率（相对节拍的慢摆）
    pitch: float            # 基底点头幅度（度）
    roll: float             # 基底侧倾幅度（度）
    pitch_offset: float     # 俯仰姿态偏置（度，正=低头）
    roll_offset: float      # 侧倾姿态偏置（度）
    low: float              # 低频（鼓点）增益
    mid: float              # 中频（人声/旋律）增益
    high: float             # 高频（镲片）增益
    body_yaw: float         # 机身随拍摆幅（度）
    head_lag: float         # 头部相对机身的滞后追随系数 0~1
    antenna: float          # 天线幅度（度）
    antenna_phase: bool = True   # True=双天线同相；False=反相
    # 以下 accent_* 仅保留字段签名：小节/时长冷却门控已移除，鼓点按瞬态直接出动作
    accent_cooldown_sec: float = 0.0  # 已废弃（不再限制大动作频率）
    accent_beats: int = 0             # 已废弃
    accent_min_energy: float = 0.4    # 已废弃
    accent_bar_beats: tuple[int, ...] = (0, 2)  # 已废弃
    accent_gain: float = 2.0          # 已废弃

ANTENNA_GRAVITY_OFFSET_DEG = 10.0  # 天线基准重力偏置


PRESETS: dict[str, Preset] = {
    # sway, pitch, roll, pitch_off, roll_off, low, mid, high, body, lag, antenna,
    # phase, cooldown, beats, min_energy
    "funk": Preset(0.42, 5.0, 8.0, 0.0, 0.0, 1.25, 1.00, 0.80, 8.0, 0.60, 12.0,
                   False, 1.8, 4, 0.4, (0, 2), 2.2),
    "edm": Preset(0.55, 9.0, 3.0, 0.0, 0.0, 1.45, 0.60, 1.10, 6.0, 0.50, 14.0,
                  True, 2.0, 4, 0.7, (0,), 2.4),  # 仅小节第 1 拍、副歌重拍
    "rock": Preset(0.36, 6.5, 6.0, -3.0, 0.0, 1.15, 1.15, 1.00, 5.0, 0.75, 11.0,
                   True, 2.2, 8, 0.4, (0, 4), 2.0),
    "hiphop": Preset(0.30, 8.5, 2.5, 2.0, 3.0, 1.40, 0.70, 0.45, 4.0, 0.35, 8.0,
                     True, 1.8, 4, 0.4, (0, 2), 2.1),
    "indie": Preset(0.26, 4.5, 4.0, 0.5, 0.0, 0.35, 1.15, 0.50, 4.0, 0.65, 7.0,
                    True, 2.0, 4, 0.6, (0,), 1.8),
    "ambient": Preset(0.16, 2.5, 2.0, 0.0, 0.0, 0.0, 0.60, 0.25, 1.5, 0.30, 4.0,
                      True, 99.0, 0, 2.0, (), 0.0),  # 禁用瞬态脉冲
    "jazz": Preset(0.22, 4.0, 4.5, 0.0, 1.5, 0.55, 1.10, 0.55, 3.0, 0.55, 7.0,
                   True, 2.0, 8, 0.5, (0, 4), 1.8),  # 摇摆、每两小节一次
    "house": Preset(0.48, 5.5, 5.0, 0.0, 0.0, 1.30, 0.95, 0.85, 7.0, 0.55, 11.0,
                    True, 1.8, 4, 0.5, (0, 2), 2.0),  # 四四拍稳定推进
    "rnb": Preset(0.24, 6.0, 4.0, 1.0, 2.5, 1.00, 1.10, 0.45, 3.5, 0.40, 7.0,
                  True, 1.8, 4, 0.5, (0, 2), 1.9),  # 慢摇 + 微歪头
    "latin": Preset(0.44, 4.5, 6.5, 0.0, 1.0, 1.20, 1.00, 0.90, 7.5, 0.65, 10.0,
                    False, 1.8, 4, 0.5, (0, 2), 2.1),  # 胯部摆动、反相天线
    "synthwave": Preset(0.34, 5.0, 4.0, 0.0, 0.0, 1.10, 0.90, 1.00, 5.0, 0.60, 12.0,
                        True, 2.2, 8, 0.5, (0, 4), 1.9),  # 慢半拍镲片
    "folk": Preset(0.20, 3.5, 3.0, 0.5, 0.0, 0.30, 1.05, 0.35, 2.5, 0.50, 5.0,
                   True, 2.5, 8, 0.6, (0,), 1.6),   # 原声轻晃
}
DEFAULT_PRESET = "indie"
ORDER = ("funk", "edm", "rock", "hiphop", "indie", "ambient",
         "jazz", "house", "rnb", "latin", "synthwave", "folk")

# 音乐态专用限位（非音乐态仍是 6°/4°/12°/s）
MUSIC_LIMITS = {"pitch": 18.0, "pulse_pitch": 20.0, "roll": 15.0,
                "yaw": 15.0, "rate": 40.0}
NECK_LIMIT = 60.0  # |head_yaw - body_yaw| 线束保护（度）


def clamp_neck(head_yaw: float, body_yaw: float) -> tuple[float, float]:
    """保证头部相对机身的偏航差不超过 60°（线束保护）。"""
    delta = math.degrees(head_yaw) - math.degrees(body_yaw)
    if abs(delta) <= NECK_LIMIT:
        return head_yaw, body_yaw
    fixed = math.radians(math.copysign(NECK_LIMIT, delta))
    return body_yaw + fixed, body_yaw


def volume_gain(volume: int | None) -> float:
    """深夜晚 0.35 / 日常 0.75–1.0 / 高燃 1.0–1.2；未知或 0 → 0.85。"""
    if volume is None or volume <= 0:
        return 0.85
    v = min(100, int(volume))
    if v <= 25:
        return 0.35
    if v <= 65:
        return 0.75 + 0.25 * (v - 26) / 39.0
    return 1.0 + 0.2 * (v - 66) / 34.0


def is_night(volume: int | None) -> bool:
    return volume is not None and 1 <= int(volume) <= 25


def next_name(name: str | None) -> str:
    """12 套顺序轮切：funk → … → folk → funk。"""
    current = name if name in ORDER else DEFAULT_PRESET
    return ORDER[(ORDER.index(current) + 1) % len(ORDER)]


def get(name: str | None) -> Preset:
    return PRESETS.get(name or DEFAULT_PRESET, PRESETS[DEFAULT_PRESET])
