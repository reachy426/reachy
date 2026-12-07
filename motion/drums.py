"""motion/drums.py — L1–L5 编排：12 维特征 → 自适应门限 → 分类 → DrumEvent。

力度用本件主频段峰值帧的原始通量（不延迟发事件），地板按本曲底噪自校准。
"""
from __future__ import annotations

import math
from collections import deque

import numpy as np

from motion import drum_classify as clf
from motion import drum_debug_bus as debug
from motion.auto_gain import AutoGain
from motion.drum_classify import Weights, sensitivity, weights_for
from motion.drum_events import DRUMS, DrumEvent, Features
from motion.noise_floor import FluxFloor
from motion.onsets import BandOnsets, Trigger
from motion.song_template import SongTemplate
from motion.spectral import N_BANDS, SpectralBank

SILENT_FLOOR, PAUSE_SEC = 0.004, 1.5

FLUX_A = 0.65
HIST = 8              # 80ms 能量历史（10ms hop）
PRE_SPAN = (4, 7)     # 起音前 40–70ms 当局部基线
POST_SPAN = (1, 3)    # 起音后 0–20ms 当峰值窗
VEL_MAX_RATIO = 3.0   # 幅度比 3× 视为满力度
SIDE_WINDOW = 0.02    # 20ms 内已检出 kick/snare → 收紧 tom
# 每件鼓的主特征频段（力度只看自己，不跨频段混算）
VEL_BANDS = {"kick": (0, 1), "snare": (5, 6), "tom": (3, 4), "hat": (10,)}
# 力度只看该件主频段的原始正半波通量峰值（绝对量，不做帧内归一）
FLUX_BANDS = {"kick": (0, 1), "snare": (5, 9), "tom": (3, 4), "hat": (10,)}


class DrumEngine:
    def __init__(self, rate: int = 16000, genre: str = "pop") -> None:
        self.bank = SpectralBank(rate)
        self.onsets = BandOnsets(N_BANDS)
        self.template = SongTemplate()
        self.noise_floor = FluxFloor()
        self._seq = 0
        self._flux = 0.0
        self._last_loud = 0.0
        self._last = Features(0, 0.0, 0.0, 1.0, True)
        self._level_ref = 0.02
        self.auto_gain = AutoGain()
        self.bpm = 0.0
        self.profile = weights_for(genre)
        self.genre = self.profile.name
        self._triggers = self._make_triggers(self.profile)
        self._energy: deque[tuple[float, ...]] = deque(maxlen=HIST)
        self._flux_hist: deque[tuple[float, ...]] = deque(maxlen=HIST)
        self._flux_peaks = {name: deque(maxlen=12) for name in DRUMS}
        # 每件鼓自己的历史峰值能量（只在它点火时更新），作为力度 0–1 参考
        # 力度参考：每类最近 12 次击打的幅值滑动最大值（只在新峰值时抬升，窗口滑走后自然回落）
        self._class_peaks = {name: deque(maxlen=12) for name in DRUMS}
        self._flux_peaks = {name: deque(maxlen=12) for name in DRUMS}
        self.vetoed = {name: 0 for name in DRUMS}   # 诊断用：被零延迟否决的次数
        self._fired_at = {name: -1e9 for name in DRUMS}
        self.last_frame = None

    @staticmethod
    def _make_triggers(profile: Weights) -> dict[str, Trigger]:
        return {name: Trigger(profile.dead_ms[i] / 1000.0)
                for i, name in enumerate(DRUMS)}

    def set_genre(self, genre: str) -> None:
        """热切换混音模板；母类变化时清空统计与歌曲指纹。"""
        profile = weights_for(genre)
        if profile.name == self.profile.name:
            return
        self.profile = profile
        self.genre = profile.name
        self._triggers = self._make_triggers(profile)
        self.reset()

    def reset(self) -> None:
        """切歌：统计窗、能量历史、基线、歌曲模板全部清空。"""
        self.onsets.reset()
        self.bank.reset()
        self.template.reset()
        self.noise_floor.reset()
        self.auto_gain = AutoGain()
        self._energy.clear()
        self._level_ref = 0.02
        self.auto_gain = AutoGain()
        # 力度参考：每类最近 12 次击打的幅值滑动最大值（只在新峰值时抬升，窗口滑走后自然回落）
        self._class_peaks = {name: deque(maxlen=12) for name in DRUMS}
        self._flux_peaks = {name: deque(maxlen=12) for name in DRUMS}
        self.vetoed = {name: 0 for name in DRUMS}   # 诊断用：被零延迟否决的次数

    def _class_peak(self, bands: tuple[int, ...]) -> float:
        rows = self._frames()[-POST_SPAN[1]:]
        return max((max(row[i] for i in bands) for row in rows), default=0.0)

    def _frames(self) -> list[tuple[float, ...]]:
        return [row[1:] for row in self._energy]

    def _at(self, at: float) -> tuple[float, ...]:
        """取最接近 at 的那一帧能量（点火帧 = 峰值帧 + 1，必须回看峰值帧）。"""
        row = min(self._energy, key=lambda item: abs(item[0] - at))
        return row[1:]

    def _pre_floor(self, bands: tuple[int, ...]) -> float:
        rows = self._frames()
        pre_rows = rows[-PRE_SPAN[1]:-PRE_SPAN[0]] or rows[:1]
        return min(max(row[i] for i in bands) for row in pre_rows)

    @staticmethod
    def _class_of(bands: tuple[int, ...]) -> str:
        return next(name for name, value in VEL_BANDS.items() if value == bands)

    def _flux_at(self, at: float, bands: tuple[int, ...]) -> float:
        """峰值帧在该件主频段上的原始正半波通量峰值（未做任何归一）。"""
        row = min(self._flux_hist, key=lambda item: abs(item[0] - at))
        return max(row[1 + i] for i in bands)

    def _velocity_flux(self, name: str, at: float) -> float:
        bands = FLUX_BANDS[name]
        value = self._flux_at(at, bands)
        history = list(self._flux_peaks[name])
        ref = 1.4 * (sorted(history)[len(history) // 2] if history else 0.0)
        self._flux_peaks[name].append(value)
        if ref <= 1e-9:
            return 0.0
        ratio = value / ref
        return max(0.0, min(1.0, 0.85 + 0.15 * math.tanh((ratio - 0.85) / 0.15))) \
            if ratio > 0.85 else max(0.0, ratio)

    def _velocity(self, bands: tuple[int, ...]) -> float:
        """起音后峰值 / 起音前局部基线 → 幅度比 → 0–1，不做归一也不跨频段。"""
        if len(self._energy) < HIST - 1:
            return 0.0
        post = self._class_peak(bands)
        pre = self._pre_floor(bands)
        history = list(self._class_peaks[self._class_of(bands)])
        ref = 1.6 * (sorted(history)[len(history) // 2] if history else 0.0)
        if post <= 0.0 or ref <= 1e-9:
            return 0.0
        # 幅度比对「该类历史中位数」：中位数不随最大击打漂移，0.3–1.0 全程有方差
        value = math.sqrt(max(0.0, post - pre)) / ref
        if value <= 0.85:
            return max(0.0, min(1.0, value))
        return min(1.0, 0.85 + 0.15 * math.tanh((value - 0.85) / 0.15))

    def feed(self, frame: np.ndarray, now: float) -> Features:
        self._seq += 1
        frame = self.auto_gain.apply(frame)
        par = self.bank.update(frame)  # 静音帧也进统计：MAD 需要底噪样本
        self.last_frame = par
        self._energy.append((now, *par.energy))
        self._flux_hist.append((now, *par.flux))
        strengths = self.onsets.strengths(par.flux, sensitivity(self.profile))
        self.noise_floor.update(par.flux, par.level, max(strengths) if strengths else 0.0)
        side = min(1.0, max(0.0, 1.0 - min(
            now - self._fired_at["kick"], now - self._fired_at["snare"]) / SIDE_WINDOW))
        scores = clf.classify(strengths, par.share, sfm_hi=par.sfm_hi,
                              decay_hi=par.decay_hi, profile=self.profile,
                              sustain=par.sustain, sfm_low=par.sfm_low,
                              energy=par.energy, flux=par.flux,
                              floors=self.noise_floor.floors,
                              template_bonus=self.template.bonus(par.share),
                              tom_suppress=side)
        fired: dict[str, float] = {}
        stamps: dict[str, float] = {}
        for name in DRUMS:
            # 分类分数已含该件自己的独立强度；再乘全局最大强度会压掉轻拍
            hit_at = self._triggers[name].update(getattr(scores, name), now, self.bpm)
            if hit_at <= 0.0:
                fired[name] = 0.0
                continue
            at = self._triggers[name].fired_at() or now
            self._fired_at[name] = at
            peak = self._class_peak(VEL_BANDS[name])
            # 参考值 = 该类击打峰值的慢 EMA（≈本歌典型满力度），避免早期 1.0 偏置
            self._class_peaks[name].append(math.sqrt(max(0.0, peak)))
            fired[name] = self._velocity(VEL_BANDS[name])
            stamps[name] = at
        best, best_score = scores.best() if scores else ("", 0.0)
        if best_score >= 0.72 and best in DRUMS:
            self.template.update(best, par.share, best_score)
        self._flux += FLUX_A * (par.flux[clf.KBODY] - self._flux) if par.flux[clf.KBODY] > self._flux \
            else 0.12 * (par.flux[clf.KBODY] - self._flux)
        if par.level >= SILENT_FLOOR:
            self._last_loud = now
            self._level_ref += 0.01 * (par.level - self._level_ref)
        tension = min(2.0, par.level / max(SILENT_FLOOR, self._level_ref))
        events = tuple(DrumEvent(stamps.get(name, now), name, value, value)
                       for name, value in fired.items() if value > 0.0)
        self._last = Features(
            self._seq, par.level, self._flux, tension,
            (now - self._last_loud) >= PAUSE_SEC,
            fired["snare"], fired["kick"], fired["hat"], fired["tom"], events)
        if debug.ACTIVE:  # 关闭时只剩一次模块属性读取
            debug.bus.publish(now, par.level, par.flux, strengths, self.noise_floor.floors,
                              (scores.kick, scores.snare, scores.tom, scores.hat), fired, best)
        return self._last

    def snapshot(self) -> Features:
        return self._last
