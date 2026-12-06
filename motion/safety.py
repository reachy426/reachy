"""舵机安全：角度限幅（clamp）工具。

所有头部俯仰/偏航/翻滚与双天线目标角度必须经过 clamp 限幅，
防止超出物理限位。限值取保守值，远小于物理极限，仅用于呼吸/波浪等微动。
"""

from __future__ import annotations

import math

# 安全限位（弧度）
HEAD_PITCH_LIMIT = math.radians(20.0)
HEAD_YAW_LIMIT = math.radians(30.0)
HEAD_ROLL_LIMIT = math.radians(15.0)
ANTENNA_LIMIT = math.radians(120.0)  # 物理约 ±175°；波浪振幅远小于此


def clamp(value: float, lo: float, hi: float) -> float:
    """将 value 限制在 [lo, hi] 区间。"""
    return max(lo, min(hi, value))


def clamp_sym(value: float, limit: float) -> float:
    """对称限幅到 [-limit, limit]。"""
    return clamp(value, -limit, limit)


# Stewart 平台联合包络：单轴 ±16°，且 |pitch| + |roll| ≤ 24°，避免 IK error
STEWART_PITCH = math.radians(16.0)
STEWART_ROLL = math.radians(16.0)
STEWART_SUM = math.radians(24.0)


def stewart_clamp(pitch: float, roll: float) -> tuple[float, float]:
    """联合限幅：先各自钳到 ±16°，再等比例压到两轴绝对值之和 ≤ 24°。"""
    p = clamp_sym(pitch, STEWART_PITCH)
    r = clamp_sym(roll, STEWART_ROLL)
    total = abs(p) + abs(r)
    if total > STEWART_SUM:
        scale = STEWART_SUM / total
        p, r = p * scale, r * scale
    return p, r
