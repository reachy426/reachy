"""motion/talking.py — 说话时随音频 RMS 包络的头部/天线微动。"""

from __future__ import annotations

import math

from reachy_mini.utils import create_head_pose

from motion.safety import ANTENNA_LIMIT, HEAD_PITCH_LIMIT, HEAD_YAW_LIMIT, clamp_sym

TALK_PITCH_AMP = math.radians(6.0)      # 说话点头幅度上限（约 2 倍）
TALK_YAW_AMP = math.radians(4.0)        # 说话摆头幅度上限（约 2 倍）
TALK_ANTENNA_AMP = math.radians(18.0)   # 天线摆动幅度上限
PITCH_FREQ = 1.4                        # 点头频率 Hz（放慢）
YAW_FREQ = 0.9
ANTENNA_FREQ = 1.2


class TalkingAnimation:
    """RMS → 围绕初始位姿的点头/摆头/天线摆动；静默（RMS=0）时静止。"""

    def pose_at(self, t: float, rms_level: float):
        level = min(1.0, float(rms_level) * 4.0)  # rms≈0.25 即满幅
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
