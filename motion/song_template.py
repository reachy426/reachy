"""motion/song_template.py — Phase C 歌曲级 12 维指纹（每类鼓一件）。

只在「单类高置信」时以 η=0.08 更新，满 6 次后启用余弦相似度加分（≤+0.20），
切歌/换模板时清空，避免上一首的频谱残影污染下一首。纯 numpy，无 I/O。
"""
from __future__ import annotations

import math

MIN_HITS = 6
ETA = 0.08
HIT_SCORE = 0.72
BONUS = 0.20


def _unit(vec) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    return [0.0] * len(vec) if norm <= 1e-9 else [v / norm for v in vec]


class SongTemplate:
    def __init__(self, classes: tuple[str, ...] = ("kick", "snare", "tom", "hat")) -> None:
        self.classes = classes
        self._eigen: dict[str, list[float]] = {}
        self._hits: dict[str, int] = {}

    def reset(self) -> None:
        self._eigen.clear()
        self._hits.clear()

    def update(self, drum: str, share: tuple[float, ...], score: float) -> None:
        """仅当该类自身高置信且未被别类压过时更新指纹。"""
        if score < HIT_SCORE or not share:
            return
        current = self._eigen.get(drum)
        if current is None:
            self._eigen[drum] = _unit(share)
        else:
            blended = [(1 - ETA) * a + ETA * b for a, b in zip(current, share)]
            self._eigen[drum] = _unit(blended)
        self._hits[drum] = self._hits.get(drum, 0) + 1

    def ready(self, drum: str) -> bool:
        return self._hits.get(drum, 0) >= MIN_HITS

    def similarity(self, drum: str, share: tuple[float, ...]) -> float:
        if not self.ready(drum) or not share:
            return 0.0
        return max(0.0, min(1.0, sum(a * b for a, b in zip(_unit(share), self._eigen[drum]))))

    def bonus(self, share: tuple[float, ...]) -> dict[str, float]:
        """本帧各类的模板加分（未激活的类不加）。"""
        return {drum: BONUS * self.similarity(drum, share) for drum in self.classes
                if self.ready(drum)}

    def hits(self, drum: str) -> int:
        return self._hits.get(drum, 0)
