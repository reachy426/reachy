"""music/delay.py — Features 时间延迟（补偿 AirPlay/HomePod 缓冲），0 时零开销。"""

from __future__ import annotations

from collections import deque


class FeatureDelay:
    def __init__(self, delay_ms: float = 0.0) -> None:
        self.delay = max(0.0, float(delay_ms)) / 1000.0
        self._queue: deque[tuple[float, object]] = deque(maxlen=600)

    def feed(self, features, now: float):
        if self.delay <= 0.0 or features is None:
            return features  # 直通，无额外开销
        self._queue.append((now, features))
        ready = None
        while self._queue and now - self._queue[0][0] >= self.delay:
            ready = self._queue.popleft()[1]
        return ready if ready is not None else self._queue[0][1]

    def reset(self) -> None:
        self._queue.clear()
