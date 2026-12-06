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
GATE_NEED = 0.25
DB_NEED = 4.0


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
    """L3 起音强度负责「何时/多响」，各组能量份额负责「是哪件」，绝对电平负责噪声门。"""
    st = strengths
    sh = share if len(share) == 12 else (0.0,) * 12
    w_body = profile.kick[1]
    w_snap, w_flat = profile.snare[1], profile.snare[2]
    w_met, w_air = profile.hh
    a_bass, a_wall = profile.alpha
    noisy = min(1.0, max(0.0, (sfm_hi - 0.12) / 0.18))
    # 五个互斥频段组（份额）：底鼓主体 / 军鼓鼓腔 / 响弦金属 / 通鼓 / 击槌起音
    low = sh[SUB] + sh[KBODY]
    body = sh[SBODY]
    snap = sh[SNAP] + sh[MET] + sh[AIR]
    drum = sh[LTOM] + sh[MTOM] + sh[HTOM]
    click = sh[KCLICK] + sh[ATK]
    total = low + body + snap + drum + click + 1e-9
    rel = {"kick": low / total, "snare": body / total, "hat": snap / total,
           "tom": drum / total}
    dom_tom = min(1.0, (sh[LTOM] + sh[MTOM]) / max(1e-9, 1.2 * sh[KBODY]))
    # 军鼓必须同时有鼓腔与响弦，只有鼓腔（通鼓/底鼓泄漏）不算
    snare_body_p = min(1.0, rel["snare"] / 0.08)
    snare_snap_p = min(1.0, rel["hat"] / 0.10)
    presence = {"kick": min(1.0, rel["kick"] / 0.30),
                "snare": min(snare_body_p, snare_snap_p),
                "hat": min(1.0, rel["hat"] / 0.12),
                "tom": min(1.0, rel["tom"] / 0.10)}
    gate = {"kick": min(1.0, max(st[SUB], st[KBODY], st[KCLICK]) / 0.20),
            "snare": min(1.0, max(st[SBODY], st[SNAP], st[ATK]) / 0.20),
            "tom": min(1.0, max(st[LTOM], st[MTOM]) / 0.15),
            "hat": min(1.0, max(st[MET], st[AIR], st[SNAP]) / 0.20)}
    # 稳态长音软扣分：持续 808 / 人声墙 / 拖尾镲片不该反复点火
    steady = (min(1.0, max(0.0, (sustain[SUB] + sustain[KBODY]) / 24.0))
              + min(1.0, max(0.0, (sustain[RES] + sustain[ATK]) / 24.0))) * 0.5 \
        if sustain else 0.0
    crushed = max(0.0, min(1.0, (decay_hi - 0.55) / 0.45))
    kick = (presence["kick"] * gate["kick"]
            * (1.0 - a_bass * steady) * (1.0 - 0.3 * crushed))
    snare = (presence["snare"] * gate["snare"] * max(0.25, noisy)
             * (1.0 - a_wall * steady) * (1.0 - 0.35 * presence["hat"])
             * (0.35 + 0.65 * w_body + 0.35 * w_snap + 0.3 * w_flat))
    tom = (presence["tom"] * gate["tom"] * dom_tom
           * (1.0 - 0.4 * presence["snare"]) * (1.0 - 0.35 * presence["kick"]))
    hat = (presence["hat"] * gate["hat"] * (1.0 - 0.4 * crushed)
           * (0.4 + 0.6 * (w_met + w_air)))
    if template_bonus:
        kick = _clip(kick + template_bonus.get("kick", 0.0))
        snare = _clip(snare + template_bonus.get("snare", 0.0))
        tom = _clip(tom + template_bonus.get("tom", 0.0))
        hat = _clip(hat + template_bonus.get("hat", 0.0))
    return Scores(_clip(kick), _clip(snare), _clip(tom), _clip(hat))


def tom_side(tom_bias: float) -> float:
    """通鼓侧倾方向：低通鼓（bias>0）向右，高通鼓向左。"""
    return -1.0 if tom_bias < 0 else 1.0
