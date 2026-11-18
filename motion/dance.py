"""motion/dance.py — 音乐律动跳舞：Move 原语 + RMS/BPM 驱动律动。

- 原子动作原语（点头/摆头/翻滚/天线波浪/身体旋转）组合成舞蹈姿态。
- 幅度由音频 RMS 能量动态缩放；节拍由能量起始点（onset）估计 BPM。
- 30Hz 非阻塞 set_target 下发，绝对时间相位；session() 并发读取麦克风 RMS。
"""

from __future__ import annotations

import asyncio
import math
import time

from reachy_mini import ReachyMini
from reachy_mini.utils import create_head_pose

from motion.safety import (
    ANTENNA_LIMIT,
    HEAD_PITCH_LIMIT,
    HEAD_ROLL_LIMIT,
    HEAD_YAW_LIMIT,
    clamp,
    clamp_sym,
)
from robot.audio import Microphone, rms

# 幅度上限（弧度，保守）
NOD_PITCH_AMP = math.radians(6.0)      # 节拍点头
SWAY_YAW_AMP = math.radians(8.0)       # 左右摆头
ROLL_AMP = math.radians(4.0)           # 头部翻滚（舞动感）
ANTENNA_AMP = math.radians(30.0)       # 天线波浪
BODY_YAW_AMP = math.radians(8.0)       # 身体旋转

DEFAULT_BPM = 120.0
ENERGY_SCALE = 5.0        # RMS 缩放系数（RMS≈0.2 即满幅）
MIN_DANCE_ENERGY = 0.02   # 低于此持续约 3s 判定音乐结束

DANCE_KEYWORDS = ("跳舞", "跳个舞", "舞蹈", "dance", "ダンス", "踊って", "踊り")


def is_dance_command(text: str) -> bool:
    """判断转写文本是否为跳舞指令。"""
    low = text.lower()
    return any(k in low for k in DANCE_KEYWORDS)


class BeatTracker:
    """能量起始点（onset）检测 + BPM 估计 + 拍内相位。"""

    def __init__(self, min_bpm: float = 70.0, max_bpm: float = 180.0) -> None:
        self.min_bpm = min_bpm
        self.max_bpm = max_bpm
        self.bpm = DEFAULT_BPM
        self.phase = 0.0
        self._baseline = 0.01
        self._intervals: list[float] = []
        self._last_onset_t: float | None = None
        self._rising = False

    def update(self, rms_value: float, t: float) -> bool:
        """喂入一帧 RMS，返回本帧是否为新节拍起始。"""
        rms_value = float(rms_value)
        self._baseline = 0.92 * self._baseline + 0.08 * rms_value  # 慢基线
        threshold = max(0.012, 1.8 * self._baseline)
        onset = False
        if not self._rising and rms_value > threshold:
            onset = True
            self._rising = True
            if self._last_onset_t is not None:
                dt = t - self._last_onset_t
                if 60.0 / self.max_bpm <= dt <= 60.0 / self.min_bpm:
                    self._intervals.append(dt)
                    if len(self._intervals) > 8:
                        self._intervals.pop(0)
            self._last_onset_t = t
        elif rms_value < self._baseline:
            self._rising = False  # 能量回落到基线以下，允许下一次 onset
        if self._intervals:
            mean = sum(self._intervals) / len(self._intervals)
            self.bpm = clamp(60.0 / mean, self.min_bpm, self.max_bpm)
        if self._last_onset_t is not None:
            self.phase = clamp((t - self._last_onset_t) * self.bpm / 60.0, 0.0, 1.0)
        return onset


class DanceAnimation:
    """RMS 能量 + 节拍相位 → 头部/天线/身体的律动姿态。"""

    def __init__(self, mini: ReachyMini) -> None:
        self.mini = mini
        self.energy = 0.0
        self.beat = BeatTracker()

    def pose_at(self, t: float):
        """由内部 energy 与 beat 生成 (head, antennas, body_yaw)。"""
        level = clamp(self.energy * ENERGY_SCALE, 0.0, 1.0)
        bpm = self.beat.bpm
        pulse = max(0.0, 1.0 - self.beat.phase) ** 2  # 拍头最强，向拍尾衰减

        nod = clamp_sym(NOD_PITCH_AMP * level * pulse, HEAD_PITCH_LIMIT)
        sway = clamp_sym(SWAY_YAW_AMP * level * math.sin(2 * math.pi * bpm / 60.0 * t), HEAD_YAW_LIMIT)
        roll = clamp_sym(ROLL_AMP * level * math.sin(2 * math.pi * bpm / 60.0 * t + math.pi / 2), HEAD_ROLL_LIMIT)
        head = create_head_pose(pitch=nod, yaw=sway, roll=roll, degrees=False)

        wave = math.sin(2 * math.pi * 2.0 * bpm / 60.0 * t)
        right = clamp_sym(ANTENNA_AMP * level * wave, ANTENNA_LIMIT)
        left = clamp_sym(-ANTENNA_AMP * level * wave, ANTENNA_LIMIT)

        body = clamp_sym(BODY_YAW_AMP * level * math.sin(2 * math.pi * bpm / 60.0 * t + math.pi), HEAD_YAW_LIMIT)
        return head, [left, right], body

    async def session(self, mic: Microphone, stop_event: asyncio.Event, duration: float = 15.0) -> None:
        """DANCING 期间并发运行：读麦克风 RMS → 更新 energy/beat。"""
        self.beat = BeatTracker()
        self.energy = 0.0
        t0 = time.monotonic()
        low = 0
        while not stop_event.is_set() and time.monotonic() - t0 < duration:
            frame = await mic.read(timeout=0.1)
            if frame is None:
                continue
            e = rms(frame)
            self.energy = e
            self.beat.update(e, time.monotonic() - t0)
            low = 0 if e > MIN_DANCE_ENERGY else low + 1
            if low >= 100:  # 连续约 3s 无音乐，提前结束
                break
        self.energy = 0.0
