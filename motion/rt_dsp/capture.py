"""motion/rt_dsp/capture.py — 原生采样率 mono 流 → 无锁环 → 独立 DSP 线程。

push() 只在采集读线程里做「mono 混缩 + 环形写入」，无分配、无锁、无 FFT；
检测全部在独立线程消费，两个线程靠 RingBuffer 解耦。
"""
from __future__ import annotations

import threading
import time
from collections import deque

import numpy as np

from motion.rt_dsp.detector import KickSnareDetector
from motion.rt_dsp.events import OnsetEvent
from motion.rt_dsp.ring import RingBuffer

BLOCK = 512          # DSP 每次消费的样本数（与真实回调块同量级）
IDLE_REANCHOR = 0.2  # 采集停顿时长（切歌/暂停/重连）超过此值就重新锚定时间轴


class RtOnsetFeed:
    def __init__(self, detector: KickSnareDetector | None = None, *,
                 block: int = BLOCK, on_event=None) -> None:
        self.detector = detector or KickSnareDetector()
        self.rate = self.detector.cfg.rate
        self._ring = RingBuffer(max(1 << 15, block * 32))
        self._chunk = np.zeros(block, dtype=np.float32)
        self._events: deque[OnsetEvent] = deque(maxlen=256)
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._on_event = on_event
        self._t0: float | None = None
        self._pushed = 0        # 累计写入环的样本数（时间轴重锚用）
        self._last_at = 0.0
        self.dropped = 0        # 环满丢弃的样本数（诊断）
        # 峰值保持：调试台按 33Hz 取数，瞬时值会漏掉 5ms 级尖峰
        self._hold = [0.0, 0.0, 0.0, 0.0]   # O_kick, O_snare, thr_kick, thr_snare

    # --- 采集侧 ---------------------------------------------------------
    def push(self, mono: np.ndarray) -> None:
        """原生采样率单声道 float32 → 环。溢出即丢，绝不阻塞采集。"""
        now = time.monotonic()
        if self._t0 is None:
            self._t0 = now
        elif now - self._last_at > IDLE_REANCHOR:   # 停过：吞掉空档，事件时间戳不漂
            self._t0 = now - self._pushed / self.rate
        self._last_at = now
        written = self._ring.write(mono)
        self._pushed += written
        if written < mono.size:
            self.dropped += int(mono.size - written)
        if written:
            self._wake.set()

    def to_mono(self, event: OnsetEvent) -> float:
        """事件音频时刻 → monotonic 时钟。"""
        return (self._t0 or time.monotonic()) + event.timestamp_ms / 1000.0

    def to_mono_ms(self, timestamp_ms: float) -> float:
        """音频时间轴毫秒 → monotonic 时钟（近失记录用）。"""
        return (self._t0 or time.monotonic()) + timestamp_ms / 1000.0

    # --- 消费侧 ---------------------------------------------------------
    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="rt-onset-dsp", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            if self._wake.wait(0.05):
                self._wake.clear()
            while True:
                n = self._ring.read_into(self._chunk)
                if n <= 0:
                    break
                detector = self.detector
                for event in detector.feed(self._chunk[:n]):
                    self._events.append(event)
                    if self._on_event is not None:
                        self._on_event(event)
                hold = self._hold      # 诊断：块内峰值保持，无分配
                hold[0] = max(hold[0], detector.kick.value)
                hold[1] = max(hold[1], detector.snare.value)
                hold[2], hold[3] = detector.kick.threshold, detector.snare.threshold
                if n < self._chunk.size:
                    break

    def take_hold(self) -> tuple[float, float, float, float]:
        """取走并清零峰值保持（O_kick, O_snare, 阈值 kick, 阈值 snare）。"""
        hold = self._hold
        out = (hold[0], hold[1], hold[2], hold[3])
        hold[0] = hold[1] = 0.0
        return out

    def drain_rejects(self) -> list[tuple]:
        """取走自上次以来的近失记录（kind, t_ms, reason, raw, thr, diag）。"""
        out: list[tuple] = []
        rejects = self.detector.rejects
        while rejects:
            out.append(rejects.popleft())
        return out

    def drain(self) -> list[OnsetEvent]:
        """取走自上次调用以来的全部事件（跨线程安全：deque.popleft 原子）。"""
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
        self.detector.reset()
