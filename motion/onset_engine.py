"""motion/onset_engine.py — DRUM_ENGINE=rt 适配层：实时事件 → 既有 Features。

48 kHz 因果检测在独立 DSP 线程里跑（motion/rt_dsp/capture.py），这里只负责：
吃 16 kHz 帧算音量/张力/低频脉动，把到达的 OnsetEvent 折算成 Features 与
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
        self._kick = self._snare = 0.0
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
        """绑定 RtOnsetFeed（采集线程 → 无锁环 → 检测线程）。"""
        self._feed = feed
        feed.detector.track_rejects = debug.ACTIVE   # 关掉时零开销

    def set_genre(self, genre: str) -> None:
        self.genre = genre           # 实时检测器与流派无关，只记录

    def reset(self) -> None:
        self._kick = self._snare = self._flux = 0.0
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

    def _pulse(self, now: float) -> None:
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
                if event.kind == "kick":
                    self._kick = max(self._kick, event.velocity)
                else:
                    self._snare = max(self._snare, event.velocity)
                self._events.append(DrumEvent(feed.to_mono(event), event.kind,
                                              event.velocity, event.velocity))
        if debug.ACTIVE and feed is not None:
            for kind, at_ms, reason, raw, thr, diag in feed.drain_rejects():
                stamp = self._feed.to_mono_ms(at_ms)
                meta = debug.bus.meta
                debug.bus.events.append({
                    "t": stamp, "drum": kind, "key": meta.key, "track": meta.name,
                    "artist": meta.artist, "pos": debug.bus.position_ms(now),
                    "clock": debug.bus.clock(now), "source": "reject",
                    "reason": reason, "raw": round(raw, 4), "thr": round(thr, 4),
                    "diag": [round(v, 4) for v in diag]})
        dt = max(0.0, now - self._last_now)
        decay = math.exp(-dt / DECAY_S)
        self._kick, self._snare = self._kick * decay, self._snare * decay
        self._last_now = now

    def _publish(self, now: float, level: float) -> None:
        """DRUM_DEBUG_UI=1 时把 O_kick/O_snare 与其阈值发到调试总线（双带轴）。

        diag 通道把门控因子也发出去：调参时直接看到「这次为什么没判 / 被判掉了」。
        """
        if not debug.ACTIVE or self._feed is None:
            return
        ok, osn, tk, ts = self._feed.take_hold()   # 块内峰值，避免 33Hz 采样漏尖峰
        shape = (ok / (ok + tk + 1e-9), osn / (osn + ts + 1e-9))
        backend = getattr(self._feed.detector, "backend", None)
        raw = tuple(float(v) for v in getattr(backend, "diag", ()))
        r_low = raw[2] if len(raw) > 2 else 0.0
        # 面板列：门控因子 + 低频主导度 + 两条武装态（与 DIAG_KEYS 前 6 项对齐）
        base = (r_low, 1.0 / (1.0 + r_low), *(raw[i] for i in (4, 5, 6, 3, 7)))
        diag = base + (float(self._feed.detector.kick.armed),
                       float(self._feed.detector.snare.armed))
        debug.bus.publish(now, level, (ok, osn), shape, (tk, ts),
                          (shape[0], shape[1], 0.0, 0.0),
                          {"kick": self._kick, "snare": self._snare}, self._best, diag,
                          record_events=False)   # 检出记录由 _pulse 写，避免力度脉冲灌进台账

    def feed(self, frame: np.ndarray, now: float) -> Features:
        self._seq += 1
        signal = np.asarray(frame, dtype=np.float32).ravel()
        if signal.size == 0:
            return self._last
        level = float(np.sqrt(np.mean(np.square(signal))))
        self._pulse(now)
        flux = self._low_flux(signal)
        self._flux += FLUX_A * (flux - self._flux) if flux > self._flux \
            else 0.12 * (flux - self._flux)
        if level >= SILENT_FLOOR:
            self._last_loud = now
            self._level_ref += 0.01 * (level - self._level_ref)
        tension = min(2.0, level / max(SILENT_FLOOR, self._level_ref))
        self._last = Features(
            self._seq, level, self._flux, tension,
            (now - self._last_loud) >= PAUSE_SEC,
            self._snare, self._kick, 0.0, 0.0, tuple(self._events))
        self._publish(now, level)
        return self._last
