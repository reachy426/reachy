"""motion/gaze.py — 人脸偏移 → 头部 yaw/pitch 注视增量。

死区 → EMA 平滑 → 限速 → 对称限幅；目标丢失(None)平滑归位到 0。
输出为弧度偏移 (yaw, pitch)，由主循环与状态动画位姿叠加。
"""

from __future__ import annotations

from typing import Optional

from reachy_mini.utils import create_head_pose

from motion.safety import HEAD_PITCH_LIMIT, HEAD_YAW_LIMIT, clamp, clamp_sym

# 注视只取安全限位的一小段。SDK 的机身相对偏航机械上限是 65°，用满会把底座带着转。
_GAZE_YAW_CAP = HEAD_YAW_LIMIT * 0.3    # 6°
_GAZE_PITCH_CAP = HEAD_PITCH_LIMIT * 0.27  # 约 4°


class GazeController:
    def __init__(self, max_yaw: float, max_pitch: float, dead_zone: float = 0.08,
                 ema: float = 0.25, rate: float = 0.7, invert_yaw: bool = False,
                 invert_pitch: bool = False) -> None:
        self.max_yaw = min(abs(max_yaw), _GAZE_YAW_CAP)
        self.max_pitch = min(abs(max_pitch), _GAZE_PITCH_CAP)
        self.dead_zone = dead_zone
        self.ema = ema
        self.rate = rate
        self.inv_yaw = -1.0 if invert_yaw else 1.0
        self.inv_pitch = -1.0 if invert_pitch else 1.0
        self.yaw = 0.0
        self.pitch = 0.0

    def update(self, target: Optional[tuple[float, float]], dt: float, gain: float = 1.0) -> tuple[float, float]:
        """喂入归一化 (dx, dy) 或 None，返回平滑后的 (yaw, pitch) 弧度偏移。"""
        if target is None:
            tyaw = tpit = 0.0  # 丢失 → 平滑归位
        else:
            dx = 0.0 if abs(target[0]) < self.dead_zone else target[0]
            dy = 0.0 if abs(target[1]) < self.dead_zone else target[1]
            tyaw = self.inv_yaw * -dx * self.max_yaw * gain  # 正 yaw 朝左，画面右侧要取反
            tpit = self.inv_pitch * dy * self.max_pitch * gain
        new_yaw = self.yaw + self.ema * (tyaw - self.yaw)
        new_pitch = self.pitch + self.ema * (tpit - self.pitch)
        step = max(0.0, self.rate * max(dt, 1e-3))
        self.yaw = clamp_sym(self.yaw + clamp(new_yaw - self.yaw, -step, step), self.max_yaw)
        self.pitch = clamp_sym(self.pitch + clamp(new_pitch - self.pitch, -step, step), self.max_pitch)
        return self.yaw, self.pitch

    def reset(self) -> None:
        self.yaw = 0.0
        self.pitch = 0.0

    def apply(self, head, target: Optional[tuple[float, float]], dt: float, gain: float = 1.0):
        """把注视偏移叠加到位姿矩阵上（右乘，小角度近似相加）。"""
        yaw, pitch = self.update(target, dt, gain)
        return head @ create_head_pose(pitch=pitch, yaw=yaw, degrees=False)
