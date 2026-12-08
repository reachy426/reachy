"""app/actions.py — 动作/姿态的动作层：库校验 + 手动姿态限幅。

所有姿态目标都经 `motion/safety.py` 的限幅再交给 SDK；界面永远拿不到越界值。
"""

from __future__ import annotations

import math
from typing import Any

from motion.safety import (
    ANTENNA_LIMIT,
    HEAD_PITCH_LIMIT,
    HEAD_ROLL_LIMIT,
    HEAD_YAW_LIMIT,
    clamp_sym,
    stewart_clamp,
)

POSE_RATE_DEG_S = 20.0
POSE_DURATION = 0.6


class ActionError(ValueError):
    """动作参数非法（越界/未知名称）。"""


def _num(payload: dict[str, Any], key: str, default: float = 0.0) -> float:
    value = payload.get(key, default)
    if not isinstance(value, (int, float)):
        raise ActionError(f"{key} 必须是数字")
    return float(value)


def sanitize_pose(payload: dict[str, Any]) -> dict[str, float]:
    """度为单位的手动姿态 → 弧度，逐项限幅（Stewart 联合包络）。"""
    pitch = clamp_sym(math.radians(_num(payload, "pitch")), HEAD_PITCH_LIMIT)
    roll = clamp_sym(math.radians(_num(payload, "roll")), HEAD_ROLL_LIMIT)
    yaw = clamp_sym(math.radians(_num(payload, "yaw")), HEAD_YAW_LIMIT)
    pitch, roll = stewart_clamp(pitch, roll)
    left = clamp_sym(math.radians(_num(payload, "antennaLeft")), ANTENNA_LIMIT)
    right = clamp_sym(math.radians(_num(payload, "antennaRight")), ANTENNA_LIMIT)
    body = clamp_sym(math.radians(_num(payload, "bodyYaw")), HEAD_YAW_LIMIT)
    return {"pitch": pitch, "roll": roll, "yaw": yaw,
            "antennaLeft": left, "antennaRight": right, "bodyYaw": body}


def pose_degrees(pose: dict[str, float]) -> dict[str, float]:
    return {key: round(math.degrees(value), 1) for key, value in pose.items()}


async def apply_pose(mini, payload: dict[str, Any]) -> dict[str, float]:
    from reachy_mini.utils import create_head_pose

    pose = sanitize_pose(payload)
    head = create_head_pose(pitch=pose["pitch"], roll=pose["roll"], yaw=pose["yaw"],
                            degrees=False)
    await _goto(mini, head, [pose["antennaLeft"], pose["antennaRight"]], pose["bodyYaw"])
    return pose_degrees(pose)


async def _goto(mini, head, antennas: list[float], body_yaw: float) -> None:
    import asyncio

    await asyncio.to_thread(mini.goto_target, head, antennas=antennas,
                            body_yaw=body_yaw, duration=POSE_DURATION, method="minjerk")


def limits() -> dict[str, float]:
    """界面滑杆用的安全值域（度）。"""
    return {
        "pitch": round(math.degrees(HEAD_PITCH_LIMIT), 1),
        "roll": round(math.degrees(HEAD_ROLL_LIMIT), 1),
        "yaw": round(math.degrees(HEAD_YAW_LIMIT), 1),
        "antenna": round(math.degrees(ANTENNA_LIMIT), 1),
        "bodyYaw": round(math.degrees(HEAD_YAW_LIMIT), 1),
        "rateDegS": POSE_RATE_DEG_S,
    }


def validate_move(kind: str, name: str) -> None:
    from motion.player import DANCES, EMOTIONS

    table = {"emotion": EMOTIONS, "dance": DANCES}.get(kind)
    if table is None:
        raise ActionError(f"未知动作类型：{kind}")
    if name not in table:
        raise ActionError(f"{kind} 库里没有 {name}")
