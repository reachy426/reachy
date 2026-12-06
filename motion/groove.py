"""motion/groove.py — 纯 numpy 音乐节拍跟踪（零 GPU、零模型）。

只看麦克风 RMS 序列：滑动能量均值 + 峰值 onset + 中位间隔估 BPM。仅在
IDLE/LISTENING、无人声、且连续稳定 ~2.5s 后才激活；人声/对话/音乐停立刻淡出。
输出极小幅度，交给 mixer → HeadLimiter（6°/4°/12°/s）硬限幅。
"""

from __future__ import annotations

import math
from collections import deque

import numpy as np

WINDOW = 200              # ~6s @30ms 帧
MIN_STABLE = 2.5          # 连续稳定节拍秒数
ONSET_RATIO = 1.6         # 当前能量 / 滑动均值 ≥ 该倍数算鼓点
MIN_BPM, MAX_BPM = 65.0, 160.0  # 有效节拍范围（人声顿挫常见 175–233，直接排除）
CV_LIMIT = 0.30           # 间隔变异系数上限：兼容真实外放 + 混响的轻微抖动
FALLBACK_BPM = 95.0       # 听歌模式保底节奏（未锁出 BPM 时轻晃）
SOUND_FLOOR = 0.006       # 底噪门限：高于它才认为还有音乐
MIN_ENERGY = 0.004        # 静音门限（RMS）
AMP_PITCH = math.radians(9.0)     # 音乐态头部目标幅度（限幅器音乐态放宽到 9°）
AMP_YAW = math.radians(4.0)
AMP_ROLL = math.radians(7.0)
AMP_ANTENNA = math.radians(8.0)
STATUS_INTERVAL = 2.5             # 终端 BPM/能量打印节流


class Groove:
    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self.active = False
        self.bpm = 0.0
        self.level = 0.0
        self._rms: deque[float] = deque(maxlen=WINDOW)
        self._onsets: deque[float] = deque(maxlen=16)
        self._last_onset = -1e9
        self._stable_since = 0.0

    def update(self, rms: float, now: float, *, voice: bool, allowed: bool,
               low_rms: float | None = None) -> None:
        if not self.enabled or voice or not allowed:
            self._fade(now, reason="人声" if voice else "非空闲态")
            return
        self._rms.append(max(0.0, float(rms if low_rms is None else low_rms)))
        if len(self._rms) < 12:
            return
        mean = float(np.mean(self._rms))
        if mean < MIN_ENERGY:
            self._fade(now, reason="安静")
            return
        if self._rms[-1] > mean * ONSET_RATIO and now - self._last_onset > 0.15:
            self._onsets.append(now)
            self._last_onset = now
        self.level = min(1.0, mean * 60.0)
        recent = [t for t in self._onsets if now - t <= 4.0]
        if len(recent) < 4:
            return
        gaps = np.diff(recent)
        period = float(np.median(gaps))
        bpm = 60.0 / period if period > 0 else 0.0
        spread = float(np.std(gaps) / max(1e-6, float(np.mean(gaps))))
        if not MIN_BPM <= bpm <= MAX_BPM or spread > CV_LIMIT:  # 人声顿挫不规则 → 不算节拍
            self._stable_since = 0.0
            return
        self.bpm = bpm
        if self.active:
            return
        if self._stable_since == 0.0:
            self._stable_since = now
        if now - self._stable_since >= MIN_STABLE:
            self.active = True
            print(f"[GROOVE] 跟随节拍 ~{self.bpm:.0f} BPM", flush=True)

    def _fade(self, now: float, *, reason: str) -> None:
        self._rms.clear()
        self._onsets.clear()
        self._stable_since = 0.0
        self.level = 0.0
        if self.active:
            self.active = False
            print(f"[GROOVE] 让位（{reason}）", flush=True)

    def fallback_pose(self, t: float, rms: float) -> tuple[float, float, float, float]:
        """听歌模式保底：没锁住 BPM 也按 ~95 BPM 轻晃，音量决定幅度。"""
        if not self.enabled or rms < SOUND_FLOOR:
            return 0.0, 0.0, 0.0, 0.0
        amp = min(1.0, rms * 50.0) * 0.55
        beat = 2 * math.pi * (FALLBACK_BPM / 60.0) * t
        return (AMP_PITCH * amp * math.sin(beat),
                AMP_YAW * amp * math.sin(beat / 2 + math.pi / 2),
                AMP_ROLL * amp * math.sin(beat / 4),
                AMP_ANTENNA * amp * math.sin(beat))

    def status_line(self, rms: float, low_rms: float) -> str:
        """终端节流状态：锁拍显示真实 BPM，保底显示 95 BPM。"""
        if self.active and self.bpm > 0.0:
            return f"[GROOVE] 锁拍 ~{self.bpm:.0f} BPM (rms={rms:.4f}, low={low_rms:.4f})"
        return f"[GROOVE] 保底 ~{FALLBACK_BPM:.0f} BPM (rms={rms:.4f}, low={low_rms:.4f})"

    def pose_at(self, t: float) -> tuple[float, float, float, float]:
        """返回 (pitch, yaw, roll, antenna) 偏移；未激活全零。"""
        if not self.active or self.level <= 0.01 or self.bpm <= 0.0:
            return 0.0, 0.0, 0.0, 0.0
        beat = 2 * math.pi * (self.bpm / 60.0) * t
        amp = min(1.0, self.level)
        return (AMP_PITCH * amp * math.sin(beat),
                AMP_YAW * amp * math.sin(beat / 2 + math.pi / 2),
                AMP_ROLL * amp * math.sin(beat / 4),
                AMP_ANTENNA * amp * math.sin(beat))
