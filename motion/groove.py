"""motion/groove.py — 音乐律动：8s 自相关 BPM + 低频瞬态直驱 + 保底基底。

输入 `motion.audio_dsp.Features`（含 seq 去重）：高置信（≥0.4）用真实 BPM 正弦，
低置信用 ~95 BPM 温和基底；低频快攻包络始终直接叠加到点头/天线，保证底鼓
一响就踩点。输出 (pitch, yaw, roll, antenna)，由 mixer → HeadLimiter 限幅。
"""

from __future__ import annotations

import math
from collections import deque

import numpy as np

from config import config
from motion.audio_dsp import Features
from motion.beat_math import at as _at
from motion.beat_math import energy_gain, fold_bpm
from music.presets import ANTENNA_GRAVITY_OFFSET_DEG, Preset, get

WINDOW_SEC, MIN_SEC, GRID = 8.0, 4.0, 0.03
MIN_BPM, MAX_BPM, CONF_GATE, FALLBACK_BPM = 65.0, 160.0, 0.4, 95.0
AMP_YAW, TRANSIENT_PITCH, TRANSIENT_ANTENNA, TRANSIENT_GAIN = (
    math.radians(4.0), math.radians(3.5), math.radians(5.0), 90.0)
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
        self.prior_bpm: float | None = None
        self._accent_at = -1e9
        self._accent_beat = -10**6
        self._snare_at = -1e9  # 首次不受“跨 4 拍”限制
        self._phase = 0.0
        self._last_peak = -1e9
        self._active_since = 0.0

    def update(self, features: Features, now: float, *, voice: bool, allowed: bool,
               prior_bpm: float | None = None) -> None:
        if features.seq == self._seq:
            return  # 同一帧被重复喂入：绝不让 50Hz 循环拉偏 BPM
        self._seq = features.seq
        self.tension = features.tension
        self._samples.append((now, features.low_flux))
        if prior_bpm is None and self.prior_bpm is not None:  # 切歌：先验失效，重回自相关
            self.prior_bpm, self.locked, self.bpm = None, False, 0.0
        folded = fold_bpm(prior_bpm)
        if folded is not None and folded != self.prior_bpm:
            self.prior_bpm, self.bpm = folded, folded
            self.locked, self.confidence = True, 1.0
            self._phase, self._last_peak = 0.0, -1e9
        if not self.enabled or voice or not allowed or features.paused:
            self._fade(voice=voice, allowed=allowed, paused=features.paused)
            return
        while self._samples and now - self._samples[0][0] > WINDOW_SEC:
            self._samples.popleft()
        self.active = True
        if self.prior_bpm is not None:  # 静态 BPM 已锁定：只做相位微调
            self._pll(features, now)
            return
        if now - self._last_estimate < 0.09:  # 约每 3 帧估一次，省 CPU
            return
        self._last_estimate = now
        self._estimate(now)

    def _pll(self, features: Features, now: float) -> None:
        """用低频峰值把基底正弦锁到真实鼓点（峰值对齐）。"""
        period = 60.0 / (self.prior_bpm or 0.0)
        if not self.prior_bpm or features.low_flux <= 0.02 or now - self._last_peak <= period * 0.4:
            return
        phase = (now + self._phase) % period
        self._phase -= 0.15 * (phase if phase < period / 2 else phase - period)
        self._last_peak = now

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
        self._samples.clear(); self._phase = 0.0
        self._active_since = 0.0
        if self.active:
            reason = "暂停" if paused else ("人声" if voice else "非空闲态")
            print(f"[GROOVE] 让位（{reason}）", flush=True)
        self.active = self.locked = False
        self._announced = False
        self.confidence = 0.0

    def pose_at(self, t: float, features: Features, preset: Preset | str | None = None,
                *, gain: float = 1.0,
                pitch_cap: float = 20.0) -> tuple[float, float, float, float, float]:
        if not self.active:
            return 0.0, 0.0, 0.0, 0.0, 0.0
        style = preset if isinstance(preset, Preset) else get(preset)
        bpm = self.bpm if self.locked else FALLBACK_BPM
        macro = energy_gain(self.tension)  # 主歌 0.4 → 副歌 1.0
        amp = min(1.0, 0.45 + 0.55 * min(1.0, self.tension)) * macro
        beat = 2 * math.pi * (bpm / 60.0) * (t + self._phase)
        transient = min(1.0, features.low_flux * TRANSIENT_GAIN) if not features.paused else 0.0
        accent_scale = self._accent_scale(t, bpm, style, transient, macro, features.snare)
        boost = max(0.0, accent_scale - 0.2) * transient  # 重拍额外摆幅
        rad = math.radians
        level = amp * max(0.0, gain)
        pitch = (rad(style.pitch) * level * math.sin(beat)
                 + TRANSIENT_PITCH * style.low * transient * gain * accent_scale
                 + rad(style.pitch_offset) * macro)
        yaw = AMP_YAW * level * math.sin(beat / 2 + math.pi / 2) + rad(3.0) * boost
        roll = (rad(style.roll) * level * math.sin(beat / 4) + rad(style.roll_offset) * macro
                + rad(3.0) * boost)
        base = rad(style.antenna) * level * math.sin(beat) + rad(ANTENNA_GRAVITY_OFFSET_DEG)
        shake = TRANSIENT_ANTENNA * style.low * transient * gain * accent_scale
        cap = min(math.radians(13), math.radians(max(1.0, pitch_cap)))
        right = base + shake
        left = base + shake if style.antenna_phase else base - shake
        antenna_cap = math.radians(30)
        return (max(-cap, min(cap, pitch)), yaw,
                max(-math.radians(9), min(math.radians(9), roll)),
                max(-antenna_cap, min(antenna_cap, right)),
                max(-antenna_cap, min(antenna_cap, left)))

    def _accent_scale(self, t: float, bpm: float, style: Preset,
                      transient: float, macro: float, snare: float = 0.0) -> float:
        """4/4 小节重拍（第 1/3 拍）+ 冷却（≥1.8s 且跨 4 拍）才放大一次。"""
        if style.accent_beats <= 0 or style.low <= 0 or style.accent_gain <= 0:
            return 0.0  # ambient 等：禁用瞬态
        if transient <= 0:
            return 0.2
        beat_index = int((t + self._phase) * bpm / 60.0)
        on_bar = (beat_index % max(1, style.accent_beats)) in style.accent_bar_beats
        cooled = (t - self._accent_at) >= max(1.8, style.accent_cooldown_sec)
        if (cooled and on_bar and macro >= style.accent_min_energy
                and beat_index - self._accent_beat >= 4):
            self._accent_at, self._accent_beat = t, beat_index
            return style.accent_gain
        # 军鼓：独立突刺，共用冷却/上限，避免 2/4 拍连发
        snare_ok = (config.music_snare_accent_enabled and snare >= 0.5
                    and style.low > 0 and style.accent_beats > 0
                    and t - self._accent_at >= max(1.8, style.accent_cooldown_sec)
                    and t - self._snare_at >= config.music_snare_cooldown_sec)
        if snare_ok:
            self._snare_at = self._accent_at = t
            return style.accent_gain
        return 0.2

    def status_line(self, features: Features) -> str:
        label = f"锁拍 ~{self.bpm:.0f} BPM" if self.locked else "瞬态/保底"
        return f"[GROOVE] {label} (conf={self.confidence:.2f}, agc={features.tension:.2f})"
