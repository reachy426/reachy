"""music/budget.py — 13 套曲风的动作预算（v2.0 表 3），供 MUSIC_MIX=v2 使用。

sway_share + hit_share 严格 = 1.0：头部可达角度池按比例分给「持续律动」与「瞬态
打击」，两条路径不再各自叠加后硬截断。ambient/jazz 感知不关闭，只降低动作幅度。
"""
from __future__ import annotations

# name: (hit_gain, hh_gain, sway_share, hit_share)
BUDGET: dict[str, tuple[float, float, float, float]] = {
    "funk": (1.05, 0.90, 0.35, 0.65),
    "edm": (1.15, 1.10, 0.25, 0.75),
    "rock": (1.05, 0.95, 0.30, 0.70),
    "metal": (1.10, 1.00, 0.20, 0.80),
    "hiphop": (1.10, 0.70, 0.30, 0.70),
    "house": (1.05, 0.95, 0.30, 0.70),
    "latin": (1.05, 0.95, 0.35, 0.65),
    "rnb": (0.85, 0.65, 0.45, 0.55),
    "synthwave": (0.95, 0.95, 0.35, 0.65),
    "indie": (0.70, 0.70, 0.45, 0.55),
    "jazz": (0.65, 0.85, 0.50, 0.50),
    "folk": (0.50, 0.55, 0.60, 0.40),
    "ambient": (0.25, 0.35, 0.75, 0.25),
}


def budget_for(name: str | None) -> tuple[float, float, float, float]:
    """未知曲风按 pop 口径：与 rock 同档。"""
    return BUDGET.get((name or "").strip().lower(), (1.0, 0.95, 0.30, 0.70))
