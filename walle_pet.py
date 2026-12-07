"""walle_pet.py — WALL-E 拟声合成 + 50Hz 阻尼姿态引擎（零外部音频文件）。

`ProceduralSynth` 纯 numpy 合成：指数滑音 chirp（叠二次谐波 + Hann 包络）与
60ms 舵机轻响。`WallePetEngine` 把「表情动作」绑成一对（音频 + 目标姿态），
`tick()` 以 50Hz 一阶低通输融 `[roll, pitch, yaw, ant_l, ant_r]`（弧度），
空闲带呼吸微动，交互期间提高跟随权重；超过 90s 无交互 → 打哈欠并进入休眠呼吸。
"""

from __future__ import annotations

import math
import time

import numpy as np

RATE = 16000
IDLE_YAWN_SEC = 90.0
# 每通道最大跟随速度（度/秒）：起势不做阶跃，天线比头灵活
MAX_RATE = np.radians([150.0, 150.0, 150.0, 200.0, 200.0])


def _fade(clip: np.ndarray, ms: float = 4.0, rate: int = RATE) -> np.ndarray:
    """首尾短淡入淡出：拼接时不产生咔哒。"""
    n = min(clip.size // 2, max(2, int(rate * ms / 1000.0)))
    if n <= 1 or clip.size < 2 * n:
        return clip
    ramp = np.linspace(0.0, 1.0, n, dtype=np.float32)
    clip[:n] *= ramp
    clip[-n:] *= ramp[::-1]
    return clip


class ProceduralSynth:
    def __init__(self, rate: int = RATE) -> None:
        self.rate = int(rate)

    def chirp(self, f0: float, f1: float, dur: float, vib: float = 0.0,
              vib_rate: float = 22.0, harm: float = 0.32, gain: float = 0.45) -> np.ndarray:
        n = max(8, int(self.rate * dur))
        t = np.arange(n, dtype=np.float64) / self.rate
        glide = f0 * (f1 / max(1.0, f0)) ** (t / max(1e-3, dur))
        freq = glide * (1.0 + vib * np.sin(2.0 * np.pi * vib_rate * t))
        phase = 2.0 * np.pi * np.cumsum(freq) / self.rate
        wave = np.sin(phase) + harm * np.sin(2.0 * phase)
        return _fade((gain * wave * np.hanning(n)).astype(np.float32), rate=self.rate)

    def servo_whir(self, dur: float = 0.06, gain: float = 0.12) -> np.ndarray:
        """动作起势前的机械底噪：低频扫频 + 带限噪声，短促不抢戏。"""
        n = max(8, int(self.rate * dur))
        t = np.arange(n, dtype=np.float64) / self.rate
        rng = np.random.default_rng(7)
        motor = np.sin(2.0 * np.pi * (95.0 + 140.0 * t / max(1e-3, dur)) * t)
        grit = rng.standard_normal(n) * 0.4
        return _fade((gain * (0.7 * motor + grit) * np.hanning(n)).astype(np.float32),
                     ms=2.0, rate=self.rate)

    def whistle(self, notes: list[tuple[float, float, float]], gain: float = 0.4,
                gap: float = 0.02) -> np.ndarray:
        """双音节/多音节哨音：notes = [(f0, f1, dur), ...]，音间留极短静音。"""
        parts: list[np.ndarray] = []
        for f0, f1, dur in notes:
            parts.append(self.chirp(f0, f1, dur, harm=0.18, gain=gain))
            if gap > 0.0:
                parts.append(np.zeros(int(self.rate * gap), dtype=np.float32))
        return np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)


# 动作表：pose=(roll, pitch, yaw, ant_l, ant_r) 度；wiggle=(deg, Hz, 轴索引) 或 None
ACTIONS: dict[str, dict] = {
    "curious": {"pose": (-9.0, 5.0, 7.0, 20.0, -6.0), "hold": 1.0,
                "wiggle": (2.5, 1.6, 3), "notes": [(500.0, 900.0, 0.26)], "vib": 0.04},
    "love_cat": {"pose": (0.0, -6.0, 0.0, 26.0, 26.0), "hold": 1.4,
                 "wiggle": (9.0, 3.0, 3), "notes": [(860.0, 1180.0, 0.16),
                                                     (1240.0, 1520.0, 0.16)], "vib": 0.10},
    "greet": {"pose": (4.0, 9.0, 0.0, 14.0, 14.0), "hold": 1.1,
              "wiggle": (7.0, 2.2, 1), "notes": [(700.0, 640.0, 0.14),
                                                 (620.0, 560.0, 0.18)], "vib": 0.02},
    "surprised": {"pose": (0.0, -11.0, -5.0, 28.0, 22.0), "hold": 0.7,
                  "wiggle": (0.0, 0.0, 0), "notes": [(760.0, 1280.0, 0.15)], "vib": 0.06},
    "yawn": {"pose": (0.0, 13.0, 0.0, -20.0, -20.0), "hold": 2.2,
             "wiggle": None, "notes": [(430.0, 170.0, 0.85)], "vib": 0.03},
}


class WallePetEngine:
    """拟声 + 姿态双出口：`drain()` 取 PCM 送 spk，`tick()` 取姿态送 mixer。"""

    def __init__(self, rate: int = RATE, now: float | None = None) -> None:
        self.synth = ProceduralSynth(rate)
        self._pose = np.zeros(5, dtype=np.float64)
        self._action: str | None = None
        self._until = 0.0
        self._started = 0.0
        self._pending: list[np.ndarray] = []
        self._t0 = time.monotonic() if now is None else now
        self.last_interaction = self._t0
        self.sleeping = False

    # ---- 音频出口 ----

    def drain(self) -> list[np.ndarray]:
        chunks, self._pending = self._pending, []
        return chunks

    def _render(self, name: str) -> np.ndarray:
        spec = ACTIONS[name]
        parts = [self.synth.servo_whir()]  # 起势前 60ms 机械声垫底
        for f0, f1, dur in spec["notes"]:
            parts.append(self.synth.chirp(f0, f1, dur, vib=spec["vib"]))
        return np.concatenate(parts)

    # ---- 触发 ----

    def trigger(self, name: str, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        if name not in ACTIONS or now < self._until:
            return False
        self._action = name
        self._started, self._until = now, now + float(ACTIONS[name]["hold"])
        self._pending.append(self._render(name))
        self.last_interaction = now
        self.sleeping = name == "yawn"
        return True

    def maybe_yawn(self, now: float) -> bool:
        """90s 无交互 → 哈欠进休眠；期间不重复触发。"""
        if self.sleeping or now - self.last_interaction < IDLE_YAWN_SEC:
            return False
        return self.trigger("yawn", now)

    def busy(self, now: float) -> bool:
        """当前表情动作是否还在保持窗口内（供事件循环避让）。"""
        return now < self._until and self._action is not None

    def note(self, now: float) -> None:
        """任何交互都唤醒：清休眠并顺延打哈欠计时。"""
        self.last_interaction = now
        self.sleeping = False

    # ---- 50Hz 姿态出口 ----

    def tick_50hz(self, now: float, dt: float) -> tuple[float, float, float, float, float]:
        active = self._action is not None and now < self._until
        spec = ACTIONS[self._action] if active and self._action else None
        if spec is not None:
            target = np.radians(np.asarray(spec["pose"], dtype=np.float64))
            wiggle = spec["wiggle"]
            if wiggle is not None and wiggle[0] > 0.0:
                amp, hz, axis = wiggle
                target[axis] += math.radians(amp) * math.sin(
                    2.0 * math.pi * hz * (now - self._started))
            alpha = 0.34
        else:
            self._action = None
            t = now - self._t0
            scale = 0.35 if self.sleeping else 1.0
            target = np.radians(np.array([
                1.2 * math.sin(2.0 * math.pi * 0.09 * t),
                2.6 * math.sin(2.0 * math.pi * 0.19 * t),
                1.0 * math.sin(2.0 * math.pi * 0.05 * t),
                6.0 * math.sin(2.0 * math.pi * 0.23 * t),
                -6.0 * math.sin(2.0 * math.pi * 0.21 * t + 1.1),
            ])) * scale
            alpha = 0.05 if self.sleeping else 0.07
        delta = alpha * (target - self._pose)
        limit = MAX_RATE * max(1e-4, dt)
        self._pose += np.clip(delta, -limit, limit)   # 一阶低通 + 速度钳位
        r, p_, y, a0, a1 = self._pose
        return float(r), float(p_), float(y), float(a0), float(a1)
