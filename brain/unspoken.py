"""Bounded raw STT fragments, separate from the last merged transcript."""
from collections import deque


class Unspoken:
    def __init__(self) -> None:
        self._parts: deque[tuple[float, str]] = deque(maxlen=3)

    def append(self, text: str, now: float) -> str:
        while self._parts and now - self._parts[0][0] > 8:
            self._parts.popleft()
        self._parts.append((now, text))
        return " ".join(text for _, text in self._parts)

    def clear(self) -> None:
        self._parts.clear()
