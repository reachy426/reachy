"""motion/rt_dsp/ring.py — 单生产者/单消费者无锁环形缓冲。

采集回调侧只做 mono 拷贝写入，DSP 线程侧批量读出；无锁、无队列、无逐样本 Python。
"""
from __future__ import annotations

import numpy as np


class RingBuffer:
    def __init__(self, capacity: int = 1 << 16) -> None:
        self._buf = np.zeros(capacity, dtype=np.float32)
        self._cap = capacity
        self._head = 0   # 写入位置
        self._tail = 0   # 读取位置

    def reset(self) -> None:
        self._head = self._tail = 0

    def __len__(self) -> int:
        return self._head - self._tail

    def write(self, data: np.ndarray) -> int:
        """写入最多可用空间，返回实际写入样本数（溢出部分丢弃，绝不阻塞）。"""
        free = self._cap - (self._head - self._tail)
        count = min(int(data.size), free)
        if count <= 0:
            return 0
        start = self._head % self._cap
        first = min(count, self._cap - start)
        self._buf[start:start + first] = data[:first]
        if count > first:
            self._buf[:count - first] = data[first:count]
        self._head += count
        return count

    def read_into(self, out: np.ndarray) -> int:
        """读出最多 out.size 个样本，返回实际读到的数量。"""
        count = min(int(out.size), self._head - self._tail)
        if count <= 0:
            return 0
        start = self._tail % self._cap
        first = min(count, self._cap - start)
        out[:first] = self._buf[start:start + first]
        if count > first:
            out[first:count] = self._buf[:count - first]
        self._tail += count
        return count
