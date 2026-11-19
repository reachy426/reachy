"""待机呼吸与天线波浪动画（30Hz 非阻塞调度）。

- 相位基于 time.monotonic() - t0 计算，禁止帧累加，避免相位漂移。
- 使用非阻塞 set_target 直接下发目标；goto_target 是阻塞式，不用于连续动画。
"""

from __future__ import annotations

import asyncio
import math
import time

from reachy_mini import ReachyMini
from reachy_mini.utils import create_head_pose

from motion import safety

CONTROL_HZ = 30.0
PERIOD = 1.0 / CONTROL_HZ

# 呼吸与波浪参数（振幅保守，弧度）
BREATH_PITCH_AMP = math.radians(6.0)   # 头部俯仰呼吸幅度（约 2 倍）
BREATH_YAW_AMP = math.radians(4.0)     # 头部偏航微摆幅度（约 2 倍）
BREATH_FREQ = 0.16                     # 呼吸频率 Hz（放慢）

WAVE_ANTENNA_AMP = math.radians(25.0)  # 天线波浪幅度
WAVE_ANTENNA_FREQ = 0.35               # 天线波浪频率 Hz（放慢）


class IdleAnimation:
    """IDLE 状态：头部正弦呼吸 + 双天线反相波浪。"""

    def __init__(self, mini: ReachyMini) -> None:
        self.mini = mini

    def _pose_at(self, t: float):
        """根据绝对时间 t（秒）计算头部 4x4 位姿与天线角度。"""
        pitch = safety.clamp_sym(
            BREATH_PITCH_AMP * math.sin(2 * math.pi * BREATH_FREQ * t),
            safety.HEAD_PITCH_LIMIT,
        )
        yaw = safety.clamp_sym(
            BREATH_YAW_AMP * math.sin(2 * math.pi * BREATH_FREQ * t + math.pi / 2),
            safety.HEAD_YAW_LIMIT,
        )
        head = create_head_pose(pitch=pitch, yaw=yaw, degrees=False)

        wave = math.sin(2 * math.pi * WAVE_ANTENNA_FREQ * t)
        right = safety.clamp_sym(WAVE_ANTENNA_AMP * wave, safety.ANTENNA_LIMIT)
        left = safety.clamp_sym(-WAVE_ANTENNA_AMP * wave, safety.ANTENNA_LIMIT)
        return head, [right, left]

    async def run(self, stop_event: asyncio.Event) -> None:
        """30Hz 循环：呼吸 + 波浪，直到 stop_event 置位。"""
        t0 = time.monotonic()
        while not stop_event.is_set():
            t = time.monotonic() - t0
            head, antennas = self._pose_at(t)
            self.mini.set_target(head=head, antennas=antennas)
            await asyncio.sleep(PERIOD)
