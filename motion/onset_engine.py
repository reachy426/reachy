"""motion/onset_engine.py — 实时判定后端（rt / adtof）→ 既有 Features。

检测在独立 DSP 线程里跑（rt: motion/rt_dsp，adtof: motion/adtof），这里只负责：
吃 16 kHz 帧算音量/张力/低频脉动，把到达的 OnsetEvent 折算成四类力度脉冲与
DrumEvent，喂给不变的 Groove/动作层。上游重采样与下游舵机都不改。
"""
from __future__ import annotations

import math
from collections import deque

import numpy as np

from motion import drum_debug_bus as debug
from motion.drum_events import DrumEvent, Features

SILENT_FLOOR, PAUSE_SEC = 0.004, 1.5
DECAY_S = 0.09          # 力度脉冲衰减（动作层要的是瞬态，不是常亮）
LOW_BAND = (60.0, 150.0)
LOW_N = 1024
FLUX_A = 0.65


class OnsetEngine:
    """与 DrumEngine 同签名（feed/snapshot/set_genre），供 AudioDsp 直接替换。"""

    def __init__(self, rate: int = 16000, genre: str = "pop") -> None:
        self.rate = int(rate)
        self.genre = genre
        self._feed = None
        self._seq = 0
        self._pulse = {"kick": 0.0, "snare": 0.0, "tom": 0.0, "hat": 0.0}
        self._flux = 0.0
        self._level_ref = 0.02
        self._last_loud = 0.0
        self._last_now = 0.0
        self._prev_mag: np.ndarray | None = None
        self._best = ""
        self._win = np.hanning(LOW_N).astype(np.float32)
        lo, hi = LOW_BAND
        step = self.rate / LOW_N
        self._low = slice(max(1, int(lo / step)), max(2, math.ceil(hi / step)))
        self._events: deque[DrumEvent] = deque(maxlen=8)
        self._last = Features(0, 0.0, 0.0, 1.0, True)

    # --- 接线 -----------------------------------------------------------
    def bind(self, feed) -> None:
        """绑定实时 feed（RtOnsetFeed / AdtofFeed：采集线程 → 环 → 检测线程）。"""
        self._feed = feed
        if hasattr(feed, "detector"):                # 只有 rt 引擎有近失遥测
            feed.detector.track_rejects = debug.ACTIVE

    def set_genre(self, genre: str) -> None:
        self.genre = genre           # 实时检测器与流派无关，只记录

    def configure(self, low_band: tuple[float, float]) -> None:
        """与 AudioDsp 同签名。ADTOF 用固定 84 带滤波组，低频桶改不了，只记录。"""
        self.low_band = tuple(low_band)

    def reset(self) -> None:
        for kind in self._pulse:
            self._pulse[kind] = 0.0
        self._flux = 0.0
        self._prev_mag = None

    def snapshot(self) -> Features:
        return self._last

    # --- 每帧 -----------------------------------------------------------
    def _low_flux(self, frame: np.ndarray) -> float:
        n = min(frame.size, LOW_N)
        mag = np.abs(np.fft.rfft(frame[-n:] * self._win[-n:], n=LOW_N))
        prev = self._prev_mag
        self._prev_mag = mag
        if prev is None:
            return 0.0
        return float(np.maximum(0.0, mag[self._low] - prev[self._low]).sum())

    def _consume(self, now: float) -> None:
        feed = self._feed
        events = feed.drain() if feed is not None else ()
        if feed is not None and events:
            self._last_now = now
            for event in events:
                self._best = event.kind
                if debug.ACTIVE:      # 判定台账：一次检出 = 一条记录（非力度脉冲）
                    meta = debug.bus.meta
                    debug.bus.events.append({
                        "t": feed.to_mono(event), "drum": event.kind,
                        "key": meta.key, "track": meta.name, "artist": meta.artist,
                        "pos": debug.bus.position_ms(now), "clock": debug.bus.clock(now),
                        "diag": [round(v, 4) for v in event.diag],
                        "velocity": round(event.velocity, 3),
                        "raw": round(event.raw_score, 4),
                        "thr": round(event.threshold, 4)})
                if event.kind in self._pulse:      # 四类（rt 只有 kick/snare）
                    self._pulse[event.kind] = max(self._pulse[event.kind], event.velocity)
                self._events.append(DrumEvent(feed.to_mono(event), event.kind,
                                              event.velocity, event.velocity))
        if debug.ACTIVE and feed is not None and hasattr(feed, "drain_rejects"):
            for kind, at_ms, reason, raw, thr, diag in feed.drain_rejects():
                stamp = feed.to_mono_ms(at_ms)
                meta = debug.bus.meta
                debug.bus.events.append({
                    "t": stamp, "drum": kind, "key": meta.key, "track": meta.name,
                    "artist": meta.artist, "pos": debug.bus.position_ms(now),
                    "clock": debug.bus.clock(now), "source": "reject",
                    "reason": reason, "raw": round(raw, 4), "thr": round(thr, 4),
                    "diag": [round(v, 4) for v in diag]})
        dt = max(0.0, now - self._last_now)
        decay = math.exp(-dt / DECAY_S)
        for kind in self._pulse:
            self._pulse[kind] *= decay
        self._last_now = now

    def _publish_adtof(self, now: float, level: float) -> bool:
        """ADTOF：四类激活 + 各自固定门限直接上图。"""
        feed = self._feed
        acts = tuple(float(v) for v in getattr(feed, "last_frame_acts", ()))
        if len(acts) < 4:
            return False
        thr = tuple(float(v) for v in getattr(feed, "thresholds", ()))
        debug.bus.publish(now, level, acts, acts, thr, acts,
                          dict(self._pulse), self._best, (), record_events=False)
        return True

    def _publish(self, now: float, level: float) -> None:
        """DRUM_DEBUG_UI=1 时把激活与阈值发到调试总线（rt 双带 / adtof 四带）。"""
        if not debug.ACTIVE or self._feed is None:
            return
        if self._publish_adtof(now, level):
            return
        ok, osn, tk, ts = self._feed.take_hold()   # 块内峰值，避免 33Hz 采样漏尖峰
        shape = (ok / (ok + tk + 1e-9), osn / (osn + ts + 1e-9))
        backend = getattr(self._feed.detector, "backend", None)
        raw = tuple(float(v) for v in getattr(backend, "diag", ()))
        r_low = raw[2] if len(raw) > 2 else 0.0
        # 面板列：门控因子 + 低频主导度 + 两条武装态（对齐 RT_DIAG）
        base = (r_low, 1.0 / (1.0 + r_low), *(raw[i] for i in (5, 6, 7, 3, 4, 8)))
        diag = base + (float(self._feed.detector.kick.armed),
                       float(self._feed.detector.snare.armed))
        debug.bus.publish(now, level, (ok, osn), shape, (tk, ts),
                          (shape[0], shape[1], 0.0, 0.0),
                          {"kick": self._pulse["kick"], "snare": self._pulse["snare"]},
                          self._best, diag,
                          record_events=False)   # 检出记录由 _pulse 写，避免力度脉冲灌进台账

    def feed(self, frame: np.ndarray, now: float) -> Features:
        self._seq += 1
        signal = np.asarray(frame, dtype=np.float32).ravel()
        if signal.size == 0:
            return self._last
        level = float(np.sqrt(np.mean(np.square(signal))))
        self._consume(now)
        flux = self._low_flux(signal)
        self._flux += FLUX_A * (flux - self._flux) if flux > self._flux \
            else 0.12 * (flux - self._flux)
        if level >= SILENT_FLOOR:
            self._last_loud = now
            self._level_ref += 0.01 * (level - self._level_ref)
        tension = min(2.0, level / max(SILENT_FLOOR, self._level_ref))
        pulse = self._pulse
        self._last = Features(
            self._seq, level, self._flux, tension,
            (now - self._last_loud) >= PAUSE_SEC,
            pulse["snare"], pulse["kick"], pulse["hat"], pulse["tom"],
            tuple(self._events))
        self._publish(now, level)
        return self._last
