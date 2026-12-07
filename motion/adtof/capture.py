"""motion/adtof/capture.py — 采集侧 → 无锁环 → 独立 DSP 线程（ADTOF 滑窗）。

采集读线程只做「原采样率 mono 写入环」，重采样/AGC/特征/ONNX/峰值拾取全在
独立线程里，主循环通过 drain() 取增量事件，不阻塞音频路径。
"""
from __future__ import annotations

import os
import threading
import time
from collections import deque

import numpy as np

from motion.adtof.peaks import Hit, Picker
from motion.adtof.stream import AdtofStream, Resampler
from motion.rt_dsp.events import OnsetEvent
from motion.rt_dsp.ring import RingBuffer

BLOCK = 1024          # DSP 线程每次消费的原生样本数
LANE = ("kick", "snare", "tom", "hat")


class AdtofFeed:
    def __init__(self, stream: AdtofStream | None = None, *, native_rate: int = 48000,
                 on_event=None) -> None:
        self.stream = stream or AdtofStream()
        self.native_rate = int(native_rate)
        self.picker = Picker()
        self.thresholds = self.picker.thresholds
        self._ring = RingBuffer(1 << 17)
        self._chunk = np.zeros(BLOCK, dtype=np.float32)
        self._events: deque[OnsetEvent] = deque(maxlen=256)
        self._wake, self._stop = threading.Event(), threading.Event()
        self._thread: threading.Thread | None = None
        self._on_event = on_event
        self._t0: float | None = None
        self._resampler: Resampler | None = None
        self.dropped = 0
        self.last_frame_acts = (0.0, 0.0, 0.0, 0.0)
        # 事件时间戳回溯：扣除已知流水线固定延迟（模型前瞻+STFT 半窗+峰选），
        # 让调试台竖线落在真实音频起音点上。ADTOF_LATENCY_MS 可覆盖（含 tap 缓冲）。
        env = os.getenv("ADTOF_LATENCY_MS", "").strip()
        self.latency_ms = float(env) if env else float(self.stream.latency_ms)

    # --- 采集侧 ---------------------------------------------------------
    def push(self, mono: np.ndarray) -> None:
        if self._t0 is None:
            self._t0 = time.monotonic()
        written = self._ring.write(mono)
        if written < mono.size:
            self.dropped += int(mono.size - written)
        if written:
            self._wake.set()

    def to_mono(self, event: OnsetEvent) -> float:
        """与 RtOnsetFeed 同签名：事件音频时刻 → monotonic 时钟（已扣流水线延迟）。"""
        return self.to_mono_ms(event.timestamp_ms)

    def to_mono_ms(self, timestamp_ms: float) -> float:
        stamp = (self._t0 or time.monotonic()) + float(timestamp_ms) / 1000.0
        return stamp - self.latency_ms / 1000.0

    def drain_rejects(self) -> list[tuple]:
        """近失遥测（与 rt feed 同格式）：(kind, at_ms, reason, raw, thr, diag)。"""
        # raw=proc（严格 < thr，倍率 <1.0）；原始激活 act 放 diag 供诊断
        return [(kind, frame * 10.0, "near", round(proc, 4), round(thr, 4),
                 (round(act, 4),))
                for kind, frame, act, proc, thr in self.picker.drain_near()]

    # --- 消费侧 ---------------------------------------------------------
    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="adtof-dsp", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            if self._wake.wait(0.05):
                self._wake.clear()
            while True:
                n = self._ring.read_into(self._chunk)
                if n <= 0:
                    break
                for hit in self._consume(self._chunk[:n]):
                    event = OnsetEvent(event_kind(hit), hit.timestamp_ms, hit.velocity,
                                       hit.raw, float(self.stream_threshold(hit)))
                    self._events.append(event)
                    if self._on_event is not None:
                        self._on_event(event)
                if n < self._chunk.size:
                    break

    def _consume(self, native: np.ndarray) -> list[Hit]:
        if self._resampler is None:
            self._resampler = Resampler(self.native_rate)
        hits: list[Hit] = []
        for frame, acts in self.stream.push(self._resampler.push(native)):
            self.last_frame_acts = tuple(float(v) for v in acts)
            hits.extend(self.picker.feed(frame, acts))
        return hits

    def stream_threshold(self, hit: Hit) -> float:
        try:
            return self.thresholds[LANE.index(hit.kind)]
        except ValueError:
            return 0.0

    def drain(self) -> list[OnsetEvent]:
        out: list[OnsetEvent] = []
        while True:
            try:
                out.append(self._events.popleft())
            except IndexError:
                return out

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=1.0)
            self._thread = None

    def reset(self) -> None:
        self._ring.reset()
        self._events.clear()
        self.picker.reset()
        self.picker.drain_near()
        self.stream.features.reset()
        self._resampler = None


def event_kind(hit: Hit) -> str:
    return hit.kind if hit.kind in LANE else "kick"
