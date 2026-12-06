"""motion/groove.py — 音乐律动：8s 自相关 BPM + 低频瞬态直驱 + 保底基底。

输入 `motion.audio_dsp.Features`（含 seq 去重）：高置信（≥0.4）用真实 BPM 正弦，
低置信用 ~95 BPM 温和基底；低频快攻包络始终直接叠加到点头/天线，保证底鼓
一响就踩点。输出 (pitch, yaw, roll, antenna)，由 mixer → HeadLimiter 限幅。
"""

from __future__ import annotations

import math
from collections import deque

import numpy as np

from motion.audio_dsp import Features
from music.presets import Preset, get

WINDOW_SEC = 8.0


def _at(array: np.ndarray, index: float) -> float:
    """把任意插值下标钳到 [0, len-1]，保证任何缓冲长度下都不越界。"""
    if array.size == 0:
        return 0.0
    return float(array[max(0, min(array.size - 1, round(index)))])
MIN_SEC = 4.0                 # 冷启动：真实音频不足 4s 时置信度记 0
MIN_BPM, MAX_BPM = 65.0, 160.0
CONF_GATE = 0.4
FALLBACK_BPM = 95.0
GRID = 0.03                   # 30ms 帧网格
AMP_PITCH = math.radians(9.0)
AMP_YAW = math.radians(4.0)
AMP_ROLL = math.radians(7.0)
AMP_ANTENNA = math.radians(8.0)
TRANSIENT_PITCH = math.radians(3.5)
TRANSIENT_ANTENNA = math.radians(5.0)
TRANSIENT_GAIN = 90.0         # 通量包络 → 瞬态幅度
STATUS_INTERVAL = 2.5


class Groove:
    def __init__(self, enabled: bool = True, *, conf_gate: float = CONF_GATE) -> None:
        self.enabled = enabled
        self.conf_gate = conf_gate
        self.active = False
        self.locked = False
        self.bpm = 0.0
        self.confidence = 0.0
        self.tension = 1.0
        self._seq = -1
        self._samples: deque[tuple[float, float]] = deque(maxlen=int(WINDOW_SEC / GRID) + 2)
        self._last_estimate = -1e9
        self._announced = False
        self._printed_bpm = 0.0
        self._printed_at = -1e9
        self._active_since = 0.0

    def update(self, features: Features, now: float, *, voice: bool, allowed: bool) -> None:
        if features.seq == self._seq:
            return  # 同一帧被重复喂入：绝不让 50Hz 循环拉偏 BPM
        self._seq = features.seq
        self.tension = features.tension
        self._samples.append((now, features.low_flux))
        if not self.enabled or voice or not allowed or features.paused:
            self._fade(voice=voice, allowed=allowed, paused=features.paused)
            return
        while self._samples and now - self._samples[0][0] > WINDOW_SEC:
            self._samples.popleft()
        self.active = True
        if now - self._last_estimate < 0.09:  # 约每 3 帧估一次，省 CPU
            return
        self._last_estimate = now
        self._estimate(now)

    def _estimate(self, now: float) -> None:
        if len(self._samples) < int(MIN_SEC / GRID):
            self.confidence = 0.0
            self.locked = False
            return
        times = np.fromiter((t for t, _ in self._samples), dtype=np.float64, count=len(self._samples))
        values = np.fromiter((v for _, v in self._samples), dtype=np.float64, count=len(self._samples))
        grid = np.arange(now - WINDOW_SEC, now, GRID)
        series = np.interp(grid, times, values)
        series -= series.mean()
        energy = float(np.dot(series, series))
        if energy < 1e-9:
            self.confidence, self.locked = 0.0, False
            return
        corr = np.correlate(series, series, mode="full")[len(series) - 1:]
        lo = max(1, round((60.0 / MAX_BPM) / GRID))
        hi = min(len(corr) - 2, round((60.0 / MIN_BPM) / GRID))
        if hi <= lo:
            self.confidence, self.locked = 0.0, False
            return
        k = lo + int(np.argmax(corr[lo:hi]))
        k = min(max(k, lo), len(corr) - 2)  # 任何长度/边界都钳在合法下标内
        lag = float(k)
        prev, cur, nxt = float(_at(corr, k - 1)), float(_at(corr, k)), float(_at(corr, k + 1))
        denom = prev - 2.0 * cur + nxt
        if abs(denom) > 1e-12:  # 抛物线插值：亚帧精度，避免 30ms 网格量化
            lag += 0.5 * (prev - nxt) / denom
        if lag / 2 >= 60.0 / MAX_BPM and _at(corr, lag / 2) > 0.8 * cur:
            lag /= 2.0  # 自相关峰常落在 2× 周期：快歌优先取半拍
        peak = cur / energy
        bpm = 60.0 / (lag * GRID)
        self.confidence = float(min(1.0, max(0.0, peak)))
        # 允许 ±2 BPM 的插值误差，超出即判为非节拍
        self.locked = (self.confidence >= self.conf_gate
                       and MIN_BPM - 2.0 <= bpm <= MAX_BPM + 2.0)
        if self.locked:
            self.bpm = min(MAX_BPM, max(MIN_BPM, bpm))
            self._active_since = self._active_since or now
            changed = abs(self.bpm - self._printed_bpm) >= 5.0
            if not self._announced or (changed and now - self._printed_at >= 2.5):
                # 仅状态切换或 BPM 变化 ≥5 才打印，避免每 90ms 刷屏
                self._announced, self._printed_bpm, self._printed_at = True, self.bpm, now
                print(f"[GROOVE] 锁拍 ~{self.bpm:.0f} BPM (conf={self.confidence:.2f})", flush=True)

    def _fade(self, *, voice: bool, allowed: bool, paused: bool) -> None:
        self._samples.clear()
        self._active_since = 0.0
        if self.active:
            reason = "暂停" if paused else ("人声" if voice else "非空闲态")
            print(f"[GROOVE] 让位（{reason}）", flush=True)
        self.active = self.locked = False
        self._announced = False
        self.confidence = 0.0

    def pose_at(self, t: float, features: Features, preset: Preset | str | None = None,
                *, gain: float = 1.0,
                pitch_cap: float = 20.0) -> tuple[float, float, float, float]:
        if not self.active:
            return 0.0, 0.0, 0.0, 0.0
        style = preset if isinstance(preset, Preset) else get(preset)
        bpm = self.bpm if self.locked else FALLBACK_BPM
        amp = min(1.0, 0.45 + 0.55 * min(1.0, self.tension))
        beat = 2 * math.pi * (bpm / 60.0) * t
        transient = min(1.0, features.low_flux * TRANSIENT_GAIN) if not features.paused else 0.0
        level = amp * max(0.0, gain)
        pitch = (style.pitch * level * math.sin(beat)
                 + TRANSIENT_PITCH * style.low * transient * gain
                 + style.offset * level * 0.5)
        yaw = AMP_YAW * level * math.sin(beat / 2 + math.pi / 2)
        roll = style.roll * level * math.sin(beat / 4)
        antenna = (style.antenna * level * math.sin(beat)
                   + TRANSIENT_ANTENNA * style.low * transient * gain)
        if style.antenna_flip:
            antenna = -antenna
        cap = min(math.radians(20), math.radians(max(1.0, pitch_cap)))
        return (max(-cap, min(cap, pitch)), yaw,
                max(-math.radians(20), min(math.radians(20), roll)),
                max(-math.radians(30), min(math.radians(30), antenna)))

    def status_line(self, features: Features) -> str:
        if self.locked:
            return (f"[GROOVE] 锁拍 ~{self.bpm:.0f} BPM "
                    f"(conf={self.confidence:.2f}, agc={features.tension:.2f})")
        return f"[GROOVE] 瞬态/保底 (conf={self.confidence:.2f}, agc={features.tension:.2f})"
