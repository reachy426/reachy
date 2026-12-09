"""motion/talking.py — 说话时随音频 RMS 包络的头部/天线微动。"""

from __future__ import annotations

import math

from reachy_mini.utils import create_head_pose

from motion.safety import (
    ANTENNA_LIMIT,
    HEAD_PITCH_LIMIT,
    HEAD_ROLL_LIMIT,
    HEAD_YAW_LIMIT,
    clamp_sym,
)

TALK_PITCH_AMP = math.radians(6.0)      # 说话点头幅度上限（约 2 倍）
TALK_YAW_AMP = math.radians(4.0)        # 说话摆头幅度上限（约 2 倍）
TALK_ANTENNA_AMP = math.radians(18.0)   # 天线摆动幅度上限
PITCH_FREQ = 1.4                        # 点头频率 Hz（放慢）
YAW_FREQ = 0.9
ANTENNA_FREQ = 1.2


class TalkingAnimation:
    """说话期保持可见头部动作；RMS 只在底噪之上继续加大。"""

    def pose_at(self, t: float, rms_level: float):
        level = min(1.0, max(0.7, float(rms_level) * 4.0))
        pitch = clamp_sym(
            TALK_PITCH_AMP * level * math.sin(2 * math.pi * PITCH_FREQ * t),
            HEAD_PITCH_LIMIT,
        )
        yaw = clamp_sym(
            TALK_YAW_AMP * level * math.sin(2 * math.pi * YAW_FREQ * t + math.pi / 3),
            HEAD_YAW_LIMIT,
        )
        head = create_head_pose(pitch=pitch, yaw=yaw, degrees=False)

        wave = math.sin(2 * math.pi * ANTENNA_FREQ * t)
        right = clamp_sym(TALK_ANTENNA_AMP * level * wave, ANTENNA_LIMIT)
        left = clamp_sym(-TALK_ANTENNA_AMP * level * wave, ANTENNA_LIMIT)
        return head, [left, right]


# 语义原语：(yaw°, pitch°, 天线°, 时长s)。每轮最多一个标签，由首帧 PCM 触发。
_GESTURES = {"nod": (0, 3, 0, 0.8), "shake": (5, 0, 0, 0.8), "tilt": (3, -2, 0, 1.0),
             "perk": (0, 0, 8, 0.8), "thinking": (0, -1, 3, 0.8), "heard": (2, 0, 0, 0.8),
             "speak": (4, -3, 0, 0.8), "laugh": (0, 2, 6, 0.6), "surprise": (0, -2.5, 9, 0.7),
             "shy": (2, 3, -8, 1.4), "agree": (0, 2.5, 2, 0.7), "curious": (4, -1, 5, 1.5),
             "think": (2, -1, 3, 1.2), "doze": (0, 4, -10, 1.6)}
_BODY_CAP = math.radians(4)
_BODY_RATE = math.radians(12)
_YAW_CAP = min(HEAD_YAW_LIMIT, math.radians(6))
_PITCH_CAP = min(HEAD_PITCH_LIMIT, math.radians(4))
_RATE = math.radians(12)


class GestureOverlay:
    """Latest trigger wins; start, replace and reset without angle jumps."""

    def __init__(self) -> None:
        self._action: str | None = None
        self._at = 0.0
        self._angles = (0.0, 0.0, 0.0)

    def trigger(self, action: str, now: float) -> None:
        if action in _GESTURES:
            self._action, self._at = action, now

    def reset(self) -> None:
        self._action = None

    def update(self, now: float, dt: float) -> tuple[float, float, float]:
        spec = _GESTURES.get(self._action or "", (0.0, 0.0, 0.0, 0.8))
        phase = (now - self._at) / spec[3]
        if phase >= 1:
            self.reset()
        envelope = math.sin(math.pi * max(0.0, min(1.0, phase))) ** 2
        yaw, pitch, antenna = (math.radians(a) * envelope for a in spec[:3])
        if self._action == "shake":
            yaw *= math.sin(2 * math.pi * phase)
        step = _RATE * max(0.0, dt)
        y, p, a = self._angles
        self._angles = (clamp_sym(y + clamp_sym(yaw - y, step), _YAW_CAP),
                        clamp_sym(p + clamp_sym(pitch - p, step), _PITCH_CAP),
                        clamp_sym(a + clamp_sym(antenna - a, step), ANTENNA_LIMIT))
        return self._angles


class BodyCue:
    """Short body-yaw acknowledgement. Later this can aim toward the user."""

    def __init__(self) -> None:
        self.value = self.target = 0.0
        self.until = 0.0

    def nudge(self, now: float, degrees: float) -> None:
        self.target, self.until = math.radians(degrees), now + 0.7

    def reset(self) -> None:
        self.value = self.target = 0.0

    def update(self, now: float, dt: float) -> float:
        if now >= self.until:
            self.target = 0.0
        step = _BODY_RATE * max(0.0, dt)
        self.value = clamp_sym(self.value + clamp_sym(self.target - self.value, step), _BODY_CAP)
        return self.value


class HeadLimiter:
    """Limit the final composed rotation, preserving translation and bounded roll."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.yaw = self.pitch = 0.0

    def apply(self, head, dt: float, *, pitch_cap: float | None = None,
              yaw_cap: float | None = None, rate: float | None = None,
              roll_cap: float | None = None):
        yaw = clamp_sym(math.atan2(head[1, 0], head[0, 0]), yaw_cap or _YAW_CAP)
        pitch = clamp_sym(math.atan2(-head[2, 0], math.hypot(head[0, 0], head[1, 0])),
                          pitch_cap or _PITCH_CAP)
        dy, dp = yaw - self.yaw, pitch - self.pitch
        distance = math.hypot(dy, dp)
        speed = _RATE if rate is None else rate
        scale = min(1.0, speed * max(0.0, dt) / distance) if distance else 0.0
        self.yaw += dy * scale
        self.pitch += dp * scale
        roll = clamp_sym(math.atan2(head[2, 1], head[2, 2]), roll_cap or HEAD_ROLL_LIMIT)
        out = head.copy()
        out[:3, :3] = create_head_pose(roll=roll, pitch=self.pitch, yaw=self.yaw, degrees=False)[:3, :3]
        return out
