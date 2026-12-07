"""motion/rt_dsp/peaks.py — Stage 4：1 帧前瞻因果自适应峰值拾取 + 力度映射。

帧 t 一到就判 t-1 是否局部峰（只引入 1 个 hop 延迟）。阈值 =
alpha * median + beta * MAD + delta + floor_gain * 近期峰值水平：中值项跟随缓慢
响度漂移，MAD 项压宽带噪声抖动，峰值项压衰减尾巴上的重复误触，delta 兜静音。
"""
from __future__ import annotations

import math
from collections import deque

import numpy as np

from motion.rt_dsp.config import EPS, OnsetConfig
from motion.rt_dsp.events import OnsetEvent


class PeakPicker:
    def __init__(self, cfg: OnsetConfig, kind: str, delta: float, refractory_s: float) -> None:
        self.cfg = cfg
        self.kind = kind
        self.delta = float(delta)
        self.refractory_ms = float(refractory_s) * 1000.0
        self._decay = math.exp(-cfg.hop_s / max(1e-3, cfg.ref_tau_s))
        self._hist: deque[float] = deque(maxlen=cfg.window_frames)   # O[t-W .. t]
        self._floor: deque[float] = deque(maxlen=max(8, round(cfg.floor_window_s / cfg.hop_s)))
        self._ref = 0.0                         # 近期峰值水平（指数衰减峰保持，仅力度归一）
        self._prev = 0.0                        # O[t-1]
        self._prev2 = 0.0                       # O[t-2]
        self._prev_at = 0.0                     # t-1 帧时刻
        self._last_at = -1e9                    # 上次触发帧时刻
        self._armed = True                      # 迟滞武装：未跌回 rearm 比例前不再点火
        self._last_peak = 0.0                   # 上次触发时的峰值
        self.reject = ""                        # 最近一次被拒的局部极大值原因
        self.reject_at = -1e9                   # 该极大值的帧时刻
        self.reject_raw = 0.0                   # 该极大值的原始值
        self.reject_thr = 0.0                   # 该帧当时的门限（不与后续帧错配）
        self.floor = 0.0                        # 近期 O 分位数（诊断）
        self.value = 0.0                        # 最近 O[t]（诊断/出图）
        self.threshold = 0.0                    # 最近一次判定阈值（诊断）
        self.median = 0.0

    def reset(self) -> None:
        self._hist.clear()
        self._floor.clear()
        self._ref = self._prev = self._prev2 = 0.0
        self._prev_at = 0.0
        self._last_at = -1e9
        self._armed = True
        self._last_peak = 0.0
        self.value = self.threshold = self.median = self.floor = 0.0
        self.reject, self.reject_at, self.reject_raw = "", -1e9, 0.0
        self.reject_thr = 0.0

    def _threshold(self) -> float:
        """因果动态阈值；窗口不够时返回 inf（冷启动绝不点火）。"""
        if len(self._hist) < min(self.cfg.warmup_frames, self.cfg.window_frames):
            return float("inf")
        arr = np.fromiter(self._hist, np.float32, len(self._hist))
        self.median = float(np.median(arr))
        mad = float(np.median(np.abs(arr - self.median)))
        # 底噪项：本曲近 1.5s 的 O 分位数（稀疏段落自动退化为 delta 下限），
        # 不再用「最响那一击」的峰值保持 —— 那会把门限钉在信号上方 3s。
        self.floor = (float(np.percentile(np.fromiter(self._floor, np.float32,
                                                      len(self._floor)), self.cfg.floor_q))
                      if len(self._floor) >= 8 else 0.0)
        # 底噪项取「峰值保持」与「近期分位数」的较大者：稀疏段落由峰值保持压尾音，
        # 连续低音（808）段落两者都高，门限不会被拉到信号下方。
        floor = max(self._ref, self.floor)
        self.threshold = (self.cfg.alpha * self.median + self.cfg.beta * mad
                          + max(self.delta, self.cfg.floor_gain * floor))
        return self.threshold

    @property
    def armed(self) -> bool:
        return self._armed

    def update(self, value: float, t_ms: float) -> OnsetEvent | None:
        value = 0.0 if value < 0.0 else float(value)
        self._ref *= self._decay                # 参考水平逐帧衰减（纯因果）
        threshold = self._threshold()           # 只用 t-1 及更早的历史
        peak, start = self._prev, self._prev_at
        # 迟滞重武装：尾音没跌回去之前不允许再点火（旧 Trigger 的 REARM，绝不加延迟）
        if not self._armed and min(peak, value) <= self.cfg.rearm_ratio * self._last_peak:
            self._armed = True
        event = None
        # 阴影窗：上一击 200ms 内只有明显更强的候选才算新的一击（衰减尾巴 ~0.3–0.5×，
        # 真实滚奏 ~0.8–1.0×），这样 100ms 级的密集 kick 不被吞、也不重复触发。
        ratio = self.cfg.shadow_ratio(self.kind)
        shadowed = (ratio > 0.0 and start - self._last_at < self.cfg.guard_ms
                    and peak < ratio * self._last_peak)
        # 1) 局部极值（唯一的前瞻，1 帧） 2) 动态阈值 3) 不应期 4) 已武装 5) 非阴影
        if (self._armed and not shadowed and peak > self._prev2 and peak >= value
                and peak > threshold
                and start - self._last_at >= self.refractory_ms):
            span = max(self._ref, 1.2 * threshold) - threshold
            velocity = min(1.0, max(0.0, (peak - threshold) / (span + EPS)))
            event = OnsetEvent(self.kind, start, velocity, peak, threshold)
            self._last_at = start
            self._last_peak = peak
            self._armed = False                 # 锁定到衰减到位
        elif peak > self._prev2 and peak >= value:
            # 局部极大但没点火：记下原因，供判定台账回溯（近失遥测）
            if shadowed:
                self.reject = "shadow"
            elif not self._armed:
                self.reject = "unarmed"
            elif start - self._last_at < self.refractory_ms:
                self.reject = "refractory"
            else:
                self.reject = "below"
            self.reject_at, self.reject_raw, self.reject_thr = start, peak, threshold
        self._ref = max(self._ref, peak)        # 把 t-1 的峰值纳入参考
        self._prev2, self._prev, self._prev_at = peak, value, t_ms
        self._hist.append(value)
        self._floor.append(value)
        self.value = value
        return event
