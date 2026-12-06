"""motion/think.py — 思考态三种表现，逐轮轮换，问到画面时绝不缩头。

0 微晃：沿用呼吸/视线底噪，不额外加动作。
1 歪头 + 天线快抖：镜头仍朝前，能看东西，最安全。
2 慢慢低头：2.5s 缓入，替代官方 `waiting`（那版是快速缩头，吓人且挡镜头）。
摄像头装在头上，所以提到画面/看东西的句子只允许 0/1。
"""
from __future__ import annotations

import math
import random

TILT = math.radians(12.0)       # 歪头角度
PITCH_DOWN = math.radians(7.0)  # 慢慢低头幅度
FLICK = math.radians(26.0)      # 天线快抖幅度
FLICK_HZ = 3.6
WINDOW = 6.0                    # 思考动作持续时间（秒）
VISION_WORDS = (
    "看到", "看见", "看一眼", "看一下", "看看", "镜头", "摄像头", "相机", "画面",
    "图片", "视频", "谁在", "我手", "桌上", "颜色", "长什么样", "这是什么",
)


def mentions_vision(text: str) -> bool:
    return any(word in (text or "") for word in VISION_WORDS)


class ThinkLayer:
    def __init__(self, seed: int = 11) -> None:
        self._rng = random.Random(seed)
        self._mode = 0
        self._start = self._until = 0.0
        self._phase = 0.0

    def begin(self, now: float, text: str = "") -> int:
        """每轮开始时挑一种表现；返回 0/1/2 方便日志。"""
        choices = [0, 1] if mentions_vision(text) else [0, 1, 2]
        self._mode = self._rng.choice(choices)
        self._start, self._until = now, now + WINDOW
        self._phase = self._rng.uniform(0.0, 2 * math.pi)
        return self._mode

    def pose(self, now: float) -> tuple[float, float, float, float] | None:
        """返回 (pitch, roll, right_antenna, left_antenna)，无动作时 None。"""
        if self._mode == 0 or not self._start <= now < self._until:
            return None
        age = now - self._start
        if self._mode == 1:
            ramp = min(1.0, age / 1.0)
            ease = ramp * ramp * (3.0 - 2.0 * ramp)
            roll = TILT * ease * (0.85 + 0.15 * math.sin(2 * math.pi * 0.35 * age))
            flick = (FLICK * math.exp(-age / 0.9)
                     * math.sin(2 * math.pi * FLICK_HZ * age + self._phase))
            return 0.0, roll, flick, -flick
        ease = min(1.0, age / 2.5) ** 2
        return PITCH_DOWN * ease, 0.0, 0.0, 0.0
