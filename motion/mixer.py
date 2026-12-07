"""motion/mixer.py — 三层动作混合器（50Hz CPU）。

L0 生命底噪：情绪调制的呼吸、间歇视线微扫、天线轻抖与情绪基线。
L1 注视/追踪：人脸偏移经 GazeController 平滑注入。
L2 语义/说话：标签微动作（GestureOverlay）+ 说话 RMS 微动（TalkingAnimation）。

所有层叠加后的最终头部目标必须经 HeadLimiter（yaw 6° / pitch 4° / 12°/s），
天线经 safety.ANTENNA_LIMIT 限幅；本模块不直接下发硬件指令。
"""

from __future__ import annotations

import math
import random

from reachy_mini.utils import create_head_pose

from config import move_parts
from motion.safety import ANTENNA_LIMIT, clamp_sym, soft_knee, stewart_clamp

CONTROL_HZ = 50.0
PERIOD = 1.0 / CONTROL_HZ

_BREATH_PITCH = math.radians(2.6)     # 呼吸俯仰幅度
_BREATH_YAW = math.radians(1.6)       # 呼吸侧摆幅度
_ANTENNA_SHIMMER = math.radians(3.0)  # 天线轻抖幅度
_SACCADE_DEG = 2.0                    # 视线微扫幅度（相对 L0 基准，度）
_SACCADE_MIN, _SACCADE_MAX = 3.0, 6.0  # 微扫间隔（秒）
_SACCADE_TAU = 0.6                    # 微扫平滑时间常数
_DOZE_PITCH_CAP = math.radians(12.0)  # 打盹态放宽低头（对话态仍 4°）
# 音乐态放开到自然舒展的幅度（仍低于硬件物理上限，颈部线束另有 60° 约束）
_MUSIC_PITCH_CAP = math.radians(18.0)  # spec：单轴 ≤18°
_MUSIC_PULSE_PITCH_CAP = math.radians(18.0)
_MUSIC_ROLL_CAP = math.radians(18.0)
_MUSIC_YAW_CAP = math.radians(15.0)
# 官方库 simple_nod 峰值 239°/s / yeah_nod 748°/s；45°/s 会把击打全部磨平
_MUSIC_RATE = math.radians(180.0)      # 非音乐态仍 12°/s
# 宠物模式（WALL-E）：表情需要抬头/歪头/转颈，比对话态宽、比音乐态慢
_PET_PITCH_CAP, _PET_ROLL_CAP, _PET_YAW_CAP = (math.radians(v) for v in (16.0, 16.0, 14.0))
_PET_RATE = math.radians(120.0)


def library_limits() -> dict[str, float]:
    """官方动作库/舞蹈剪辑共用的幅度与限速（剪辑走同一个 HeadLimiter）。"""
    return {"pitch_cap": _MUSIC_PITCH_CAP, "yaw_cap": _MUSIC_YAW_CAP,
            "roll_cap": _MUSIC_ROLL_CAP, "rate": _MUSIC_RATE}


class MotionMixer:
    def __init__(self, idle, talking, gaze, overlay, body, limiter, affect,
                 *, hz: float = CONTROL_HZ, seed: int = 7) -> None:
        self.period = 1.0 / max(20.0, min(60.0, hz))  # 50Hz 默认
        self.idle, self.talking, self.gaze = idle, talking, gaze
        self.overlay, self.body, self.limiter, self.affect = overlay, body, limiter, affect
        self._rng = random.Random(seed)
        self._saccade = (0.0, 0.0)
        self._next_saccade = _SACCADE_MIN
        self._antiphase = 0.0

    # --- L0 生命底噪 ---
    def _life(self, t: float, dt: float):
        affect = self.affect
        if t >= self._next_saccade:
            self._next_saccade = t + self._rng.uniform(_SACCADE_MIN, _SACCADE_MAX)
            self._saccade = (self._rng.uniform(-_SACCADE_DEG, _SACCADE_DEG),
                             self._rng.uniform(-_SACCADE_DEG / 2, _SACCADE_DEG / 2))
        mix = 1.0 - math.exp(-max(0.0, dt) / _SACCADE_TAU)
        self._antiphase += (self._saccade[0] - self._antiphase) * mix  # 平滑趋近，不跳变
        breath = 2 * math.pi * affect.breath_rate * t
        pitch = _BREATH_PITCH * math.sin(breath) + math.radians(affect.pitch_offset)
        yaw = _BREATH_YAW * math.sin(breath / 2 + math.pi / 2) + math.radians(self._antiphase)
        head = create_head_pose(pitch=pitch, yaw=yaw, degrees=False)
        base = math.radians(affect.antenna_base)
        shimmer = _ANTENNA_SHIMMER * math.sin(2 * math.pi * 0.31 * t) * (0.3 + 0.7 * affect.arousal)
        return head, [clamp_sym(base + shimmer, ANTENNA_LIMIT),
                      clamp_sym(base - shimmer, ANTENNA_LIMIT)]

    def compose(self, now: float, dt: float, t: float, *, speaking: bool, rms: float,
                face, gaze_gain: float,
                groove: tuple[float, ...] | None = None, music_pulse: bool = False,
                think: tuple[float, float, float, float] | None = None,
                hit: tuple[float, ...] | None = None, preset: str | None = None,
                pet: tuple[float, float, float, float, float] | None = None):
        """返回最终 (head, antennas, body_yaw)；head 已过硬限幅。"""
        head, antennas = self._life(t, dt)                      # L0
        sway = tuple(groove or (0.0,) * 5)
        sway = sway if len(sway) == 5 else (sway + (sway[-1],) * (5 - len(sway)))[:5]
        beat = tuple(hit or (0.0,) * 5)
        beat = beat if len(beat) == 5 else (beat + (beat[-1],) * (5 - len(beat)))[:5]
        music = any(abs(v) > 1e-6 for v in sway) or any(abs(v) > 1e-6 for v in beat)
        parts = move_parts() if music else frozenset()
        if music:  # 唯一出口：角度预算 + 软膝，sway 与 hit 不再各自叠加后硬截断
            from music.budget import budget_for
            hit_gain, hh_gain, sway_share, hit_share = budget_for(preset)
            if "head" in parts:      # 头部不参与时整块跳过：呼吸/注视照旧，不产生抖动
                pitch = soft_knee(sway[0] * sway_share + beat[0] * hit_share * hit_gain,
                                  _MUSIC_PITCH_CAP)
                yaw = soft_knee(sway[1] * sway_share + beat[1] * hit_share * hit_gain,
                                _MUSIC_YAW_CAP)
                roll = soft_knee(sway[2] * sway_share + beat[2] * hit_share * hit_gain,
                                 _MUSIC_ROLL_CAP)
                pitch, roll = stewart_clamp(pitch, roll)   # 联合包络：|pitch|+|roll| ≤ 24°
                head = head @ create_head_pose(pitch=pitch, yaw=yaw, roll=roll, degrees=False)
            if "antennas" in parts:
                right = sway[3] * sway_share + beat[3] * hit_share * hh_gain
                left = sway[4] * sway_share + beat[4] * hit_share * hh_gain
                antennas = [clamp_sym(antennas[0] + right, ANTENNA_LIMIT),
                            clamp_sym(antennas[1] + left, ANTENNA_LIMIT)]
        if speaking:
            talk_head, talk_antennas = self.talking.pose_at(t, rms)   # L2 说话层
            head = head @ talk_head
            antennas = [clamp_sym(a + b, ANTENNA_LIMIT)
                        for a, b in zip(antennas, talk_antennas, strict=True)]
        if face is not None and gaze_gain > 0.0:                # L1
            head = self.gaze.apply(head, face, dt, gaze_gain * self.affect.gaze_gain)
        if think is not None:                                    # 思考态：歪头/缓低头 + 天线快抖
            head = head @ create_head_pose(pitch=think[0], roll=think[1], degrees=False)
            antennas = [clamp_sym(a + b, ANTENNA_LIMIT) for a, b in zip(antennas, think[2:4])]
        if pet is not None:                                      # PET：拟声同步表情
            head = head @ create_head_pose(pitch=pet[1], yaw=pet[2], roll=pet[0], degrees=False)
            antennas = [clamp_sym(a + v, ANTENNA_LIMIT)
                        for a, v in zip(antennas, pet[3:5], strict=True)]
        yaw, pitch, perk = self.overlay.update(now, dt)         # L2 语义微动作
        head = head @ create_head_pose(yaw=yaw, pitch=pitch, degrees=False)
        antennas = [clamp_sym(a + sign * perk, ANTENNA_LIMIT)
                    for a, sign in zip(antennas, (1, -1), strict=True)]
        if self.affect.dozing:
            return (self.limiter.apply(head, dt, pitch_cap=_DOZE_PITCH_CAP), antennas,
                    self.body.update(now, dt))
        if music or pet is not None:  # 出口前再套联合包络：L0 呼吸/overlay 也会加俯仰与侧倾
            yaw = math.atan2(head[1, 0], head[0, 0])
            pitch = math.atan2(-head[2, 0], math.hypot(head[0, 0], head[1, 0]))
            roll = math.atan2(head[2, 1], head[2, 2])
            pitch, roll = stewart_clamp(pitch, roll)
            head = create_head_pose(pitch=pitch, yaw=yaw, roll=roll, degrees=False)
            if music:
                pitch_cap = _MUSIC_PULSE_PITCH_CAP if music_pulse else _MUSIC_PITCH_CAP
                caps = (_MUSIC_YAW_CAP, _MUSIC_ROLL_CAP, _MUSIC_RATE)
            else:
                pitch_cap, caps = _PET_PITCH_CAP, (_PET_YAW_CAP, _PET_ROLL_CAP, _PET_RATE)
            return (self.limiter.apply(head, dt, pitch_cap=pitch_cap,
                                      yaw_cap=caps[0], roll_cap=caps[1], rate=caps[2]),
                    antennas,
                    self.body.update(now, dt) * (1.0 if "body" in parts else 0.0))
        return self.limiter.apply(head, dt), antennas, self.body.update(now, dt)
