"""motion/drum_classify.py — L4 多标签软证据分类。

判定用「稳态超出量的帧内占比」当证据：kick 的低频主体、snare 的鼓腔+响弦、
tom 的低中通鼓、hihat 的金属高频各自占多少份额，天然互相抑制，不需要几何平均
或硬切除。L3 的 MAD 归一化强度仍负责「有多响」（velocity）与是否点火。
同拍允许多件并存（kick + hihat 很常见）。
"""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Weights:
    """8 大混音母类先验（spec v2.0 表 2）：只调权重与扣分，不夺感知。"""

    name: str
    kick: tuple[float, float, float]      # sub / kick_body / kick_click
    snare: tuple[float, float, float]     # snare_body / snare_snap / 平坦度
    hh: tuple[float, float]               # metallic / high_air
    alpha: tuple[float, float]            # 低频长音扣分 / 中频墙扣分
    k: tuple[float, float, float, float]  # MAD 灵敏度 kick / snare / tom / hh
    dead_ms: tuple[float, float, float, float]


WEIGHTS: dict[str, Weights] = {
    "edm": Weights("edm", (0.38, 0.42, 0.20), (0.22, 0.53, 0.25), (0.72, 0.28),
                   (0.20, 0.30), (2.0, 2.0, 2.2, 1.7), (55, 50, 55, 35)),
    "hiphop": Weights("hiphop", (0.45, 0.40, 0.15), (0.28, 0.47, 0.25), (0.80, 0.20),
                      (0.42, 0.28), (2.1, 2.0, 2.3, 1.6), (65, 55, 60, 32)),
    "rock": Weights("rock", (0.15, 0.55, 0.30), (0.40, 0.38, 0.22), (0.78, 0.22),
                    (0.25, 0.45), (2.2, 2.3, 2.1, 2.0), (60, 55, 55, 40)),
    "metal": Weights("metal", (0.12, 0.43, 0.45), (0.32, 0.45, 0.23), (0.76, 0.24),
                     (0.25, 0.50), (2.1, 2.3, 2.2, 1.9), (42, 48, 45, 30)),
    "funk": Weights("funk", (0.15, 0.60, 0.25), (0.42, 0.38, 0.20), (0.74, 0.26),
                    (0.25, 0.40), (2.1, 2.1, 1.9, 1.7), (55, 45, 50, 32)),
    "rnb": Weights("rnb", (0.35, 0.50, 0.15), (0.35, 0.40, 0.25), (0.80, 0.20),
                   (0.32, 0.30), (1.9, 1.9, 2.2, 1.8), (65, 55, 60, 40)),
    "pop": Weights("pop", (0.25, 0.50, 0.25), (0.32, 0.45, 0.23), (0.76, 0.24),
                   (0.25, 0.42), (2.2, 2.2, 2.2, 1.8), (60, 55, 55, 38)),
    "acoustic": Weights("acoustic", (0.10, 0.68, 0.22), (0.38, 0.37, 0.25), (0.72, 0.28),
                        (0.45, 0.42), (2.5, 2.3, 2.4, 1.9), (70, 60, 65, 45)),
}
PARENT = {"edm": "edm", "house": "edm", "synthwave": "edm", "hiphop": "hiphop",
          "rock": "rock", "metal": "metal", "funk": "funk", "rnb": "rnb",
          "pop": "pop", "indie": "rock", "ambient": "acoustic", "jazz": "acoustic",
          "latin": "funk", "folk": "acoustic"}


def weights_for(genre: str | None) -> Weights:
    key = (genre or "").strip().lower()
    return WEIGHTS.get(key) or WEIGHTS[PARENT.get(key, "pop")]


def sensitivity(weights: Weights) -> tuple[float, ...]:
    """把每类 k 摊到 12 维频段，供 onsets 当门限灵敏度。"""
    kk, ks, kt, kh = weights.k
    return (kk, kk, kt, kt, kt, ks, ks, ks, kk, ks, kh, kh)

SUB, KBODY, LTOM, MTOM, HTOM, SBODY, RES, ATK, KCLICK, SNAP, MET, AIR = range(12)


@dataclass(frozen=True)
class Scores:
    kick: float
    snare: float
    tom: float
    hat: float

    def as_dict(self) -> dict[str, float]:
        return {"kick": self.kick, "snare": self.snare, "tom": self.tom, "hat": self.hat}

    def best(self) -> tuple[str, float]:
        return max(self.as_dict().items(), key=lambda kv: kv[1])


def _clip(value: float) -> float:
    return max(0.0, min(1.0, value))


def _pair(a: float, b: float) -> float:
    return math.sqrt(max(0.0, a) * max(0.0, b))


def shares(sustain: tuple[float, ...]) -> tuple[float, ...]:
    """12 维稳态超出量 → 帧内占比（和恒为 1），作为分类证据。"""
    total = sum(sustain) + 1e-9
    return tuple(value / total for value in sustain)


def classify(strengths: tuple[float, ...], share: tuple[float, ...], *,
             sfm_hi: float, decay_hi: float, profile: Weights,
             template_bonus: dict[str, float] | None = None,
             sustain: tuple[float, ...] = ()) -> Scores:
    """strengths = 12 维逐频段起音强度；share = 同帧 PSD 能量占比。

    share 决定「是谁」（低频份额=底鼓、鼓腔份额=军鼓、通鼓份额=tom、金属份额=hihat），
    strengths 决定「此刻响没响」。稳态超出量（dB）只做长音/拖尾软扣分。
    系数是合成 stem 上标定的起点，Phase C 用真实分轨回归。
    """
    sh = share or (0.0,) * 12
    w_sub, w_body, w_click = profile.kick
    w_sbody, w_snap, w_flat = profile.snare
    w_met, w_air = profile.hh   # w_air 在 16k 下并入 metallic（见 spectral）
    a_bass, a_wall = profile.alpha
    low = min(1.0, (sh[SUB] + sh[KBODY]) / 0.50)
    body = min(1.0, sh[SBODY] / 0.30)
    res = min(1.0, (sh[RES] + sh[SNAP] + sh[MET] + sh[AIR]) / 0.15)
    high = min(1.0, (sh[SNAP] + sh[MET] + sh[AIR]) / 0.20)
    tom_low = min(1.0, (sh[LTOM] + sh[MTOM]) / 0.50)
    noisy = min(1.0, max(0.0, (sfm_hi - 0.12) / 0.18))
    crushed = _clip((decay_hi - 0.55) / 0.45)
    steady = (min(1.0, max(0.0, (sustain[SUB] + sustain[KBODY]) / 24.0))
              + min(1.0, max(0.0, (sustain[RES] + sustain[ATK]) / 24.0))) * 0.5 \
        if sustain else 0.0
    met_gate = min(1.0, (sh[MET] + sh[AIR]) / 0.10)
    snap_free = 1.0 - min(1.0, (sh[SNAP] + sh[MET] + sh[AIR]) / 0.15)
    hh = _clip((w_met * high + w_air * min(1.0, (sh[AIR]) / 0.10) * 0.5
                + 0.25 * noisy - 0.5 * low - 0.25 * crushed)
               / max(1e-9, w_met + w_air) * met_gate)
    snare = _clip((w_sbody * body + w_snap * res + w_flat * noisy) * noisy
                  - 0.5 * low - 0.4 * hh - a_wall * steady)
    kick = _clip((w_sub * min(1.0, sh[SUB] / 0.10) + w_body * min(1.0, sh[KBODY] / 0.35)
                  + w_click * res) / max(1e-9, w_sub + w_body)
                 - 0.45 * min(1.0, (sh[SNAP] + sh[MET]) / 0.15)
                 - 0.3 * hh - a_bass * steady)
    tom = _clip(tom_low * (0.55 + 0.45 * res) * snap_free * noisy
                - 0.8 * kick - 0.5 * snare - 0.8 * hh)
    if template_bonus:
        kick = _clip(kick + template_bonus.get("kick", 0.0))
        snare = _clip(snare + template_bonus.get("snare", 0.0))
        tom = _clip(tom + template_bonus.get("tom", 0.0))
        hh = _clip(hh + template_bonus.get("hat", 0.0))
    return Scores(kick, snare, tom, hh)


def tom_side(tom_bias: float) -> float:
    """通鼓侧倾方向：低通鼓（bias>0）向右，高通鼓向左。"""
    return -1.0 if tom_bias < 0 else 1.0
