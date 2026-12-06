"""motion/affect.py — 2D 连续情绪状态机（纯 CPU，零模型）。

valence ∈ [-1, 1] 效价、arousal ∈ [0, 1] 唤醒度；无交互时指数衰减回中性，
空闲超过阈值平滑打盹（微低头、天线低垂、呼吸变慢），开口/人脸立即唤醒。
只输出标量偏置，动作叠加与限幅交给 motion/mixer.py。
"""

from __future__ import annotations

import math

NEUTRAL_AROUSAL = 0.35     # 清醒平静时的基准唤醒
DOZE_AROUSAL = 0.05        # 打盹目标
WAKE_AROUSAL = 0.55        # 唤醒瞬间的唤醒度下限
ANTENNA_CAP = 40.0         # 天线情绪基线硬限（度）；打盹垂到 -35°

# 标签 → (Δvalence, Δarousal)。每轮最多一个标签，由首帧 PCM 触发。
TAG_EFFECTS: dict[str, tuple[float, float]] = {
    "nod": (0.10, 0.05),
    "agree": (0.14, 0.03),
    "laugh": (0.22, 0.18),
    "surprise": (-0.05, 0.30),
    "shake": (-0.15, 0.10),
    "tilt": (0.05, 0.08),
    "curious": (0.08, 0.16),
    "think": (0.00, 0.06),
    "shy": (-0.10, -0.06),
    "doze": (-0.05, -0.30),
    "perk": (0.06, 0.14),
}


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


class Affect:
    def __init__(self, doze_after: float = 900.0, valence_tau: float = 90.0,
                 arousal_tau: float = 120.0, *, now: float = 0.0) -> None:
        self.valence = 0.0
        self.arousal = NEUTRAL_AROUSAL
        self.dozing = False
        self.doze_after = max(1.0, doze_after)
        self.valence_tau = max(1.0, valence_tau)
        self.arousal_tau = max(1.0, arousal_tau)
        self._now = self._touch_at = now
        self._edge: str | None = None

    # --- 输入 ---
    def touch(self, now: float) -> None:
        """任何交互都重置空闲计时，打盹中则唤醒。"""
        self._now = max(self._now, now)
        self._touch_at = self._now
        if self.dozing:
            self.wake(now)

    def wake(self, now: float) -> None:
        self._now = max(self._now, now)
        self._touch_at = now
        was_dozing = self.dozing
        self.dozing = False
        self.arousal = max(self.arousal, WAKE_AROUSAL)
        if was_dozing:
            self._edge = "wake"
            print("[AFFECT] 唤醒", flush=True)

    def on_speech(self, now: float) -> None:
        """VAD 起音：立即醒来并抬高唤醒度。"""
        self.wake(now)
        self.arousal = _clamp(self.arousal + 0.10, 0.0, 1.0)

    def on_interrupt(self, now: float) -> None:
        """用户打断播报：唤醒度上跳（后续自然衰减）。"""
        self.touch(now)
        self.arousal = _clamp(self.arousal + 0.20, 0.0, 1.0)

    def on_tag(self, action: str, now: float) -> None:
        delta = TAG_EFFECTS.get(action)
        if delta is None:
            return
        self.touch(now)
        self.valence = _clamp(self.valence + delta[0], -1.0, 1.0)
        self.arousal = _clamp(self.arousal + delta[1], 0.0, 1.0)

    # --- 时间推演 ---
    def update(self, now: float, *, active: bool = False) -> None:
        """按经过时间衰减；空闲超过 doze_after 进入打盹。

        active=True（THINKING/SPEAKING 等忙态）冻结空闲计数，长回复/搜索不会打盹。
        """
        dt = max(0.0, now - self._now)
        self._now = max(self._now, now)
        if active:
            self._touch_at = self._now  # 忙态持续刷新，不计入打盹时长
        idle = self._now - self._touch_at
        if not self.dozing and idle >= self.doze_after:
            self.dozing = True
            self._edge = "sleep"
            print(f"[AFFECT] 进入打盹（空闲 {idle:.0f}s ≥ {self.doze_after:.0f}s）", flush=True)
        if self.dozing and idle < self.doze_after:
            self.dozing = False
            self._edge = "wake"
            print("[AFFECT] 唤醒", flush=True)
        target = DOZE_AROUSAL if self.dozing else NEUTRAL_AROUSAL
        self.arousal += (target - self.arousal) * (1.0 - math.exp(-dt / self.arousal_tau))
        self.valence *= math.exp(-dt / self.valence_tau)  # 回中性
        self.valence = _clamp(self.valence, -1.0, 1.0)
        self.arousal = _clamp(self.arousal, 0.0, 1.0)

    def take_edge(self) -> str | None:
        edge, self._edge = self._edge, None
        return edge

    @property
    def idle(self) -> float:
        return max(0.0, self._now - self._touch_at)

    # --- 供混合器读取的标量偏置 ---
    @property
    def breath_rate(self) -> float:
        """呼吸频率 Hz：0.10（打盹）→ 0.32（兴奋）。"""
        return 0.10 + 0.22 * self.arousal

    @property
    def antenna_base(self) -> float:
        """天线共同基线（度，正=上扬）：情绪上扬、专注微抬、打盹低垂。"""
        if self.dozing:
            return -35.0  # 双天线垂落，肉眼可辨
        base = 18.0 * self.valence + 8.0 * (self.arousal - NEUTRAL_AROUSAL)
        return _clamp(base, -ANTENNA_CAP, ANTENNA_CAP)

    @property
    def gaze_gain(self) -> float:
        """追踪灵敏度系数：困倦时归零(不打盹时被脸拉回抬头)，兴奋时跟得紧。"""
        return 0.0 if self.dozing else 0.35 + 0.65 * self.arousal

    @property
    def pitch_offset(self) -> float:
        """头部俯仰偏置（度，正=低头）：打盹微低头，兴奋微抬头。"""
        return 10.5 if self.dozing else -0.6 * (self.arousal - NEUTRAL_AROUSAL)

    def snapshot(self) -> str:
        return (f"[AFFECT] v={self.valence:+.2f} a={self.arousal:.2f} "
                f"doze={self.dozing} ant={self.antenna_base:+.1f}°")
