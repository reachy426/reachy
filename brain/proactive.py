"""brain/proactive.py — 克制的主动欢迎：离开够久 + 回来稳定 + 冷却。

只输出一次问候文本，动作/语音由 motion_loop 负责；非空闲态一律不触发，
避免打断对话或思考。
"""

from __future__ import annotations

GREETING = "回来啦"
STABLE_SEC = 1.0  # 人脸需连续稳定该时长，防路过误触


class Greeter:
    def __init__(self, enabled: bool = True, away_sec: float = 600.0,
                 cooldown_sec: float = 1800.0, stable_sec: float = STABLE_SEC) -> None:
        self.enabled = enabled
        self.away_sec = max(1.0, away_sec)
        self.cooldown_sec = max(1.0, cooldown_sec)
        self.stable_sec = max(0.0, stable_sec)
        self._away_since: float | None = None
        self._returned_at: float | None = None
        self._last = -1e9

    def update(self, now: float, face_present: bool, idle: bool) -> str | None:
        if not self.enabled:
            return None
        if not face_present:
            if self._away_since is None:
                self._away_since, self._returned_at = now, None
            return None
        if self._away_since is None:
            return None  # 一直都在，不算回来
        if self._returned_at is None:
            self._returned_at = now
            if now - self._away_since < self.away_sec:
                self._away_since = None  # 离开太短，重新计时
                return None
        if now - self._returned_at < self.stable_sec:
            return None
        if not idle or now - self._last < self.cooldown_sec:
            return None
        self._last, self._away_since, self._returned_at = now, None, None
        return GREETING
