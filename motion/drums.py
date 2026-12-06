"""motion/drums.py — L1–L5 编排：帧 → 12 维特征 → 自适应门限 → 软证据分类 → 事件。

对外只给 Features（含 velocity 与事件元组），运动侧完全不知道频谱细节。
切歌/换模板时清空 MAD 缓冲，避免上一首的统计残影。
"""
from __future__ import annotations

import numpy as np

from motion import drum_classify as clf
from motion.drum_classify import Weights, sensitivity, weights_for
from motion.drum_events import DRUMS, DrumEvent, Features
from motion.onsets import BandOnsets, Trigger
from motion.spectral import N_BANDS, SpectralBank

SILENT_FLOOR, PAUSE_SEC = 0.004, 1.5
FLUX_A = 0.65


class DrumEngine:
    def __init__(self, rate: int = 16000, genre: str = "pop") -> None:
        self.bank = SpectralBank(rate)
        self.onsets = BandOnsets(N_BANDS)
        self._seq = 0
        self._flux = 0.0
        self._peak = 0.0        # 未归一电平峰值（快攻慢放），用于 velocity
        self._last_loud = 0.0
        self._last = Features(0, 0.0, 0.0, 1.0, True)
        self._level_ref = 0.02
        self.bpm = 0.0
        self.profile = weights_for(genre)
        self.genre = self.profile.name
        self._triggers = self._make_triggers(self.profile)
        self.last_frame = None

    @staticmethod
    def _make_triggers(profile: Weights) -> dict[str, Trigger]:
        return {name: Trigger(profile.dead_ms[i] / 1000.0)
                for i, name in enumerate(DRUMS)}

    def set_genre(self, genre: str) -> None:
        """热切换混音模板；母类变化时清空统计缓冲。"""
        profile = weights_for(genre)
        if profile.name == self.profile.name:
            return
        self.profile = profile
        self.genre = profile.name
        self._triggers = self._make_triggers(profile)
        self.onsets.reset()
        self.bank.reset()

    def reset(self) -> None:
        self.onsets.reset()
        self.bank.reset()

    def feed(self, frame: np.ndarray, now: float) -> Features:
        self._seq += 1
        par = self.bank.update(frame)  # 静音帧也要进统计：MAD 需要底噪样本
        self.last_frame = par
        strengths = self.onsets.strengths(par.flux, sensitivity(self.profile))
        scores = clf.classify(strengths, par.share, sfm_hi=par.sfm_hi,
                              decay_hi=par.decay_hi, profile=self.profile,
                              sustain=par.sustain)
        # 起音强度调制：份额回答「是什么」，强度回答「此刻响没响」，两者相乘才有点火形状
        # 起音强度调制：份额回答「是什么」，强度回答「此刻响没响」；多件同拍互不抢
        loudest = max(strengths) if strengths else 0.0
        # 每件鼓用自己频段的瞬态峰值（dB 余量）当 velocity，保留强弱梯度
        from motion.drum_classify import (
            AIR,
            ATK,
            KBODY,
            KCLICK,
            LTOM,
            MET,
            MTOM,
            SBODY,
            SNAP,
            SUB,
        )
        band_map = {"kick": (SUB, KBODY, KCLICK), "snare": (SBODY, SNAP, ATK),
                    "tom": (LTOM, MTOM), "hat": (MET, AIR, SNAP)}
        fired: dict[str, float] = {}
        for name in DRUMS:
            gated = getattr(scores, name) * loudest
            hit_at = self._triggers[name].update(gated, now, self.bpm)
            peak_db = max((par.sustain[i] for i in band_map[name]), default=0.0)
            fired[name] = min(1.0, peak_db / 12.0) if hit_at > 0.0 else 0.0
        self._flux += FLUX_A * (par.flux[clf.KBODY] - self._flux) if par.flux[clf.KBODY] > self._flux \
            else 0.12 * (par.flux[clf.KBODY] - self._flux)
        if par.level >= SILENT_FLOOR:
            self._last_loud = now
            self._level_ref += 0.01 * (par.level - self._level_ref)
        tension = min(2.0, par.level / max(SILENT_FLOOR, self._level_ref))
        events = tuple(DrumEvent(now, name, value, value)
                       for name, value in fired.items() if value >= 0.12)
        self._last = Features(
            self._seq, par.level, self._flux, tension,
            (now - self._last_loud) >= PAUSE_SEC,
            fired["snare"], fired["kick"], fired["hat"], fired["tom"], events)
        return self._last

    def snapshot(self) -> Features:
        return self._last
