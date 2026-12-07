"""motion/rt_dsp/detector.py — 实时 Kick/Snare 因果检测器（对外唯一入口）。

任意长度 PCM 块 → 内部 hop 累积 → Hann/2048 STFT → Stage1 HPSS → Stage2+3 激活
后端 → Stage4 峰值拾取。零未来帧，算法延迟 = 1 个 hop + 1 帧前瞻 ≈ 10.7 ms。
"""
from __future__ import annotations

import time
from collections import deque
from dataclasses import replace

import numpy as np

from motion.rt_dsp.backend import ActivationBackend, SubbandFluxBackend
from motion.rt_dsp.calibrate import BandCalibrator
from motion.rt_dsp.config import OnsetConfig, from_env
from motion.rt_dsp.events import OnsetEvent
from motion.rt_dsp.hpss import CausalHPSS
from motion.rt_dsp.peaks import PeakPicker


class KickSnareDetector:
    def __init__(self, cfg: OnsetConfig | None = None,
                 backend: ActivationBackend | None = None) -> None:
        self.cfg = cfg or from_env()
        self.backend = backend or SubbandFluxBackend(self.cfg)
        self.hpss = CausalHPSS(self.cfg)
        self.calibrator = BandCalibrator(self.cfg)
        cfg = self.cfg
        self.kick = PeakPicker(cfg, "kick", cfg.delta_kick, cfg.refractory_kick_s)
        self.snare = PeakPicker(cfg, "snare", cfg.delta_snare, cfg.refractory_snare_s)
        self._win = np.hanning(cfg.n_fft).astype(np.float32)
        self._frame = np.zeros(cfg.n_fft, dtype=np.float32)
        self._pending = np.zeros(0, dtype=np.float32)   # 不足一个 hop 的尾巴
        self._index = 0                                  # 已产出的 hop 帧数
        self.last_frame_ms = 0.0      # 最近一帧 DSP 耗时
        self.trace: list[tuple[float, float, float, float, float]] | None = None
        self.track_rejects = False    # 近失遥测（仅调试台开启）
        self.rejects: deque[tuple] = deque(maxlen=64)
        self._diag: tuple[float, ...] = tuple(getattr(self.backend, "diag", ()))
        self._diag_prev: tuple[float, ...] = ()
        self._reject_at = {"kick": -1e9, "snare": -1e9}
        self._last_kick_at = -1e9
        self._fired: dict[str, tuple[float, float]] = {}   # kind -> (帧时刻, raw)，合并用

    def reset(self) -> None:
        self.hpss.reset()
        self.backend.reset()
        self.kick.reset()
        self.snare.reset()
        self._frame[:] = 0.0
        self._pending = np.zeros(0, dtype=np.float32)
        self._index = 0
        self.rejects.clear()

    def enable_trace(self, on: bool = True) -> None:
        """记录每帧 (t_ms, O_kick, O_snare, thr_kick, thr_snare)，供离线出图。"""
        self.trace = [] if on else None

    def feed(self, pcm: np.ndarray) -> tuple[OnsetEvent, ...]:
        """喂任意长度 float32 PCM（单声道），返回本块内触发的事件。"""
        x = np.ascontiguousarray(pcm, dtype=np.float32).ravel()
        if x.size == 0:
            return ()
        if self._pending.size:
            x = np.concatenate((self._pending, x))
        hop = self.cfg.hop
        frames = x.size // hop
        events: list[OnsetEvent] = []
        for i in range(frames):
            chunk = x[i * hop:(i + 1) * hop]
            self._frame[:-hop] = self._frame[hop:]       # 原地移位，无分配
            self._frame[-hop:] = chunk
            events.extend(self._process())
        self._pending = x[frames * hop:].copy()
        return tuple(events)

    def _process(self) -> list[OnsetEvent]:
        started = time.perf_counter()
        mag = np.abs(np.fft.rfft(self._frame * self._win))
        perc = self.hpss.update(mag)
        if self.calibrator.observe(perc):      # 开场自校准：频段搬到位后重算切片
            retune = getattr(self.backend, "retune", None)
            if retune is not None:
                retune()
            print(f"[ONSET] 频段自校准：{self.calibrator.summary()}", flush=True)
        kick, snare = self.backend.activations(perc)
        self._diag_prev, self._diag = self._diag, tuple(getattr(self.backend, "diag", ()))
        t_ms = self._index * self.cfg.hop_s * 1000.0
        self._index += 1
        out: list[OnsetEvent] = []
        fired = (self.kick.update(kick, t_ms), self.snare.update(snare, t_ms))
        for event in fired:
            if event is None:
                continue
            if (event.kind == "kick"
                    and event.timestamp_ms - self._last_kick_at < self.cfg.shadow_ms
                    and self._click_ratio() < self.cfg.shadow_click_min):
                continue        # 尾音：低频通量还在涨但没有新的锤头瞬态
            last = self._fired.get(event.kind)
            if last is not None and abs(event.timestamp_ms - last[0]) < self.cfg.merge_ms(event.kind):
                if event.raw_score <= last[1]:     # ±60ms 内只留最强的一击
                    continue
                if out:
                    out.pop()
            if event.kind == "kick":
                self._last_kick_at = event.timestamp_ms
            self._fired[event.kind] = (event.timestamp_ms, event.raw_score)
            out.append(replace(event, diag=self._diag_prev))   # 峰值帧诊断随事件带走
        if self.track_rejects:            # 判定台账：解释「为什么这一击没判」
            for picker in (self.kick, self.snare):
                self._maybe_reject(picker)
                picker.reject = ""        # 本帧已消费：绝不与后续帧的诊断错配
        if self.trace is not None:
            self.trace.append((t_ms, kick, snare, self.kick.threshold, self.snare.threshold))
        self.last_frame_ms = (time.perf_counter() - started) * 1000.0
        return out

    def _click_ratio(self) -> float:
        """当前帧的锤头证据 d_click / d_kick（尾音≈0，真实起音≈0.3）。"""
        backend = self.backend
        d_kick = float(getattr(backend, "d_kick", 0.0))
        if d_kick <= 0.0:
            return 0.0
        return float(getattr(backend, "d_click", 0.0)) / d_kick

    def _maybe_reject(self, picker: PeakPicker) -> None:
        """把显著的被拒局部极大值记进队列（限幅 + 同类最小间隔）。"""
        if not picker.reject or picker.reject_at <= self._reject_at[picker.kind]:
            return
        if picker.reject_thr <= 0.0:      # 冷启动窗口内没有有效门限，不记
            return
        if picker.reject_raw < self.cfg.reject_min_ratio * picker.reject_thr:
            return
        if picker.reject_at - self._reject_at[picker.kind] < self.cfg.reject_gap_s * 1000:
            return
        self._reject_at[picker.kind] = picker.reject_at
        self.rejects.append((picker.kind, picker.reject_at, picker.reject,
                             picker.reject_raw, picker.reject_thr, self._diag_prev))
