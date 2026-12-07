"""motion/adtof/peaks.py — ADTOF 官方峰值后处理的因果版（延迟 3 帧 ≈ 30 ms）。

官方 madmom 风格流程（scripts/adtof_support 用的同一套）：
  1) proc = max(0, act - 移动平均(±pre_avg/post_avg))          ← 斜率检测，压宽尾巴
  2) 局部极大：proc 在 [t-pre_max, t+post_max] 内最大且 ≥ threshold
  3) combine：2 帧内的峰合并取最高
这里逐帧实现，只需要「当前帧 + 1 帧未来」就能算 1)/2)，再加 2 帧完成 3)：
总前瞻 3 帧，与滑窗前瞻串联后总计 A+3 帧。
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

FPS = 100
THRESHOLDS = {"kick": 0.22, "snare": 0.24, "tom": 0.32, "hat": 0.22}
PRE_AVG, POST_AVG = 10, 1     # 0.10 s / 0.01 s
PRE_MAX, POST_MAX = 2, 1      # 0.02 s / 0.01 s
COMBINE = 2                   # 0.02 s


@dataclass(frozen=True)
class Hit:
    kind: str
    timestamp_ms: float
    velocity: float
    raw: float


def pick_peaks(acts, threshold: float, fps: int = FPS) -> list[tuple[int, float]]:
    """离线整段：与官方 NotePeakPickingProcessor 等价（供测试/对照用）。"""
    import numpy as np

    act = np.asarray(acts, dtype=np.float32).reshape(-1)
    if act.size == 0:
        return []
    kernel = np.ones(PRE_AVG + 1 + POST_AVG, dtype=np.float32) / (PRE_AVG + 1 + POST_AVG)
    avg = np.convolve(np.pad(act, (PRE_AVG, POST_AVG), mode="edge"), kernel, "valid")
    proc = np.maximum(0.0, act - avg)
    size = PRE_MAX + 1 + POST_MAX
    windows = np.stack([np.pad(proc, (PRE_MAX, POST_MAX), mode="edge")[k:k + act.size]
                        for k in range(size)])
    is_peak = (proc >= windows.max(axis=0)) & (proc >= threshold)
    idx = np.where(is_peak)[0]
    kept: list[int] = []
    if idx.size:
        group = [int(idx[0])]
        for i in idx[1:]:
            if i - group[-1] <= COMBINE:
                group.append(int(i))
            else:
                kept.append(max(group, key=lambda j: proc[j]))
                group = [int(i)]
        kept.append(max(group, key=lambda j: proc[j]))
    return [(i, float(proc[i]) / float(act[i] + 1e-9)) for i in kept]


class ChannelPicker:
    """单类因果版：proc 斜率 + ±pre/post_max 局部极大 + combine 合并。"""

    def __init__(self, kind: str, threshold: float | None = None) -> None:
        self.kind = kind
        self.threshold = THRESHOLDS[kind] if threshold is None else threshold
        self._hist: deque[tuple[int, float]] = deque(maxlen=PRE_AVG + POST_MAX + PRE_MAX + 4)
        self._frame = -1
        self._pending: tuple[int, float, float] | None = None   # (帧号, proc, act)

    def reset(self) -> None:
        self._hist.clear()
        self._frame = -1
        self._pending = None

    def _at(self, frame: int) -> float:
        for f, value in reversed(self._hist):
            if f == frame:
                return value
        return 0.0

    def push(self, frame: int, value: float) -> Hit | None:
        """推进到指定帧号（真实帧号，调用方给）；返回 combine 确认的命中。"""
        self._frame = frame
        self._hist.append((frame, max(0.0, float(value))))
        centre = self._frame - POST_MAX
        if centre - PRE_AVG < 0:
            return None
        window = [self._at(f) for f in range(centre - PRE_AVG, self._frame + 1)]
        avg = sum(window) / len(window)
        proc = max(0.0, self._at(centre) - avg)
        local_max = max(self._at(f) for f in range(centre - PRE_MAX, self._frame + 1))
        is_peak = proc >= self.threshold and self._at(centre) >= local_max
        hit = None
        if is_peak:
            if self._pending is None or centre - self._pending[0] <= COMBINE:
                if self._pending is None or proc > self._pending[1]:
                    self._pending = (centre, proc, self._at(centre))
            else:
                hit = self._emit()
                self._pending = (centre, proc, self._at(centre))
        elif self._pending is not None and centre - self._pending[0] > COMBINE:
            hit = self._emit()
        return hit

    def _emit(self) -> Hit | None:
        pending, self._pending = self._pending, None
        if pending is None:
            return None
        frame, _proc, act = pending
        return Hit(self.kind, frame * 1000.0 / FPS, min(1.0, act), act)

    def flush(self) -> Hit | None:
        return self._emit()


class Picker:
    """四类并行（kick / snare / tom / hat），与 ADTOF 的输出通道一致。"""

    def __init__(self) -> None:
        self.channels = [ChannelPicker(kind) for kind in ("kick", "snare", "tom", "hat")]
        self.thresholds = [c.threshold for c in self.channels]

    def reset(self) -> None:
        for channel in self.channels:
            channel.reset()

    def feed(self, frame: int, acts) -> list[Hit]:
        out = []
        for channel, value in zip(self.channels, acts):
            hit = channel.push(frame, float(value))
            if hit is not None:
                out.append(hit)
        return out
