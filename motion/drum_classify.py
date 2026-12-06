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
             sfm_hi: float, decay_hi: float, profile: Weights, sfm_low: float = 0.3,
             template_bonus: dict[str, float] | None = None,
             sustain: tuple[float, ...] = (), tom_suppress: float = 0.0,
             energy: tuple[float, ...] = ()) -> Scores:
    """用「组间能量比」判身份：比值与响度无关，天然互斥，多件同拍不互稀释。

    kick:   tom/low 低 且 met/low 低
    tom:    tom/low 高 且 met/low 极低 且 body/low 中等
    snare:  met/low 高 且 body/low 高
    hat:    met/low 高 且 body/low 低
    另用 L3 起音强度做形状门（无起音不评），模板余弦加分为可选加分。
    """
    en = energy if len(energy) == 12 else (0.0,) * 12
    st = strengths
    sh = share if len(share) == 12 else (0.0,) * 12
    w_body = profile.kick[1]
    w_snap = profile.snare[1]
    w_met, w_air = profile.hh

    frame_total = sum(en) + 1e-12

    def ratio(num: tuple[int, ...], den: tuple[int, ...]) -> float:
        top = sum(en[i] for i in num)
        # 分母加帧内总能量的 3%：低频接近零时（off-beat 镲片）比值不会虚高
        bottom = sum(en[i] for i in den) + 0.03 * frame_total
        return top / bottom

    def ramp(value: float, lo: float, hi: float) -> float:
        if hi <= lo:
            return 1.0 if value >= hi else 0.0
        return max(0.0, min(1.0, (value - lo) / (hi - lo)))

    tom_low = ratio((LTOM, MTOM, HTOM), (SUB, KBODY))
    body_low = ratio((SBODY,), (SUB, KBODY))
    met_low = ratio((MET, AIR, SNAP), (SUB, KBODY))
    met_body = ratio((MET, AIR, SNAP), (SBODY,))
    kick = ramp(1.0 - tom_low, 0.0, 0.30) * ramp(0.50 - met_low, 0.0, 0.40)
    tom = (ramp(tom_low, 1.30, 2.20) * ramp(0.35 - met_low, 0.0, 0.30)
           * ramp(body_low, 0.50, 1.00)
           * (1.0 - 0.65 * max(0.0, min(1.0, tom_suppress))))
    # 军鼓：鼓腔能量 + 响弦/沙带噪声，并要求低中频平坦度像噪声（军鼓 .67 / 军鼓底噪）
    # 军鼓：鼓腔能量高 + 响弦/沙带与高频之比不像纯镲片（hat+kick 的 met/body 会 >2）
    snare = (ramp(body_low, 1.45, 2.20) * ramp(2.00 - met_body, 0.0, 0.60)
             * ramp(sfm_low, 0.55, 0.68)
             * max(0.25, min(1.0, (sfm_hi - 0.12) / 0.18)))
    hat = (ramp(met_low, 1.10, 2.00) * (1.0 - 0.5 * ramp(body_low, 3.0, 5.0))
           * (1.0 - 0.40 * max(0.0, min(1.0, (decay_hi - 0.55) / 0.45))))
    # 起音形状门：只有本件频段此刻有起音才评（Trigger 另管迟滞与死区）
    gate = {"kick": min(1.0, max(st[SUB], st[KBODY]) / 0.20),
            "snare": min(1.0, max(st[SBODY], st[SNAP]) / 0.20),
            "tom": min(1.0, max(st[LTOM], st[MTOM]) / 0.20),
            "hat": min(1.0, max(st[MET], st[AIR], st[SNAP]) / 0.20)}
    # 份额只做同级互斥的轻修正（同一频段组内的相对强弱）
    kick *= gate["kick"] * (1.0 - 0.20 * min(1.0, sh[LTOM] / max(1e-6, sh[KBODY])))
    snare *= gate["snare"] * (0.85 + 0.15 * w_snap)
    tom *= gate["tom"] * (0.85 + 0.15 * w_body)
    hat *= gate["hat"] * (0.85 + 0.15 * (w_met + w_air))
    if template_bonus:
        kick = _clip(kick + template_bonus.get("kick", 0.0))
        snare = _clip(snare + template_bonus.get("snare", 0.0))
        tom = _clip(tom + template_bonus.get("tom", 0.0))
        hat = _clip(hat + template_bonus.get("hat", 0.0))
    return Scores(_clip(kick), _clip(snare), _clip(tom), _clip(hat))


def tom_side(tom_bias: float) -> float:
    """通鼓侧倾方向：低通鼓（bias>0）向右，高通鼓向左。"""
    return -1.0 if tom_bias < 0 else 1.0
