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
                   (0.20, 0.30), (2.0, 2.0, 2.2, 1.7), (55, 50, 55, 60)),
    "hiphop": Weights("hiphop", (0.45, 0.40, 0.15), (0.28, 0.47, 0.25), (0.80, 0.20),
                      (0.42, 0.28), (2.1, 2.0, 2.3, 1.6), (65, 55, 60, 60)),
    "rock": Weights("rock", (0.15, 0.55, 0.30), (0.40, 0.38, 0.22), (0.78, 0.22),
                    (0.25, 0.45), (2.2, 2.3, 2.1, 2.0), (60, 55, 55, 60)),
    "metal": Weights("metal", (0.12, 0.43, 0.45), (0.32, 0.45, 0.23), (0.76, 0.24),
                     (0.25, 0.50), (2.1, 2.3, 2.2, 1.9), (42, 48, 45, 60)),
    "funk": Weights("funk", (0.15, 0.60, 0.25), (0.42, 0.38, 0.20), (0.74, 0.26),
                    (0.25, 0.40), (2.1, 2.1, 1.9, 1.7), (55, 45, 50, 60)),
    "rnb": Weights("rnb", (0.35, 0.50, 0.15), (0.35, 0.40, 0.25), (0.80, 0.20),
                   (0.32, 0.30), (1.9, 1.9, 2.2, 1.8), (65, 55, 60, 60)),
    "pop": Weights("pop", (0.25, 0.50, 0.25), (0.32, 0.45, 0.23), (0.76, 0.24),
                   (0.25, 0.42), (2.2, 2.2, 2.2, 1.8), (60, 55, 55, 60)),
    "acoustic": Weights("acoustic", (0.10, 0.68, 0.22), (0.38, 0.37, 0.25), (0.72, 0.28),
                        (0.45, 0.42), (2.5, 2.3, 2.4, 1.9), (70, 60, 65, 60)),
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
             energy: tuple[float, ...] = (), flux: tuple[float, ...] = (),
             floors: tuple[float, ...] = ()) -> Scores:
    """四类判定只用「逐频段独立起音强度」+ 局部特征，禁止跨频段份额互相比拼。

    12 个频段各自有 Median+MAD 门限（onsets.py），强度互不影响；这里只做组合：
    kick 看 sub/kick_body 独立强度，snare 看 body+snap 的线性融合 + 平坦度，
    tom 看通鼓三带并扣掉强 kick/snare 的同帧泄漏，hihat 看金属带。
    强度是「该频段自己有多异常」，强底鼓不会把踩镲的强度分母拉高。
    """
    st = strengths
    w_body = profile.kick[1]
    w_snap = profile.snare[1]
    w_met, w_air = profile.hh

    def ramp(value: float, lo: float, hi: float) -> float:
        if hi <= lo:
            return 1.0 if value >= hi else 0.0
        return max(0.0, min(1.0, (value - lo) / (hi - lo)))

    noisy = max(0.0, min(1.0, (sfm_hi - 0.10) / 0.25))
    low = max(st[SUB], st[KBODY])
    body, snap = st[SBODY], max(st[SNAP], st[ATK] * 0.7)
    metal = max(st[MET], st[AIR])
    tom = max(st[LTOM], st[MTOM], st[HTOM] * 0.7)
    # 存在性门：静音频段的 MAD 归一化会虚高（微小抖动也 1.0），
    # 所以每个鼓件还要求自己主频段的**原始正半波通量**超过绝对地板。
    fl = flux if len(flux) == 12 else (0.0,) * 12
    f0 = floors if len(floors) == 12 else (0.35,) * 12

    def gate(bands: tuple[int, ...], raw: float, lo: float = 0.9,
             hi: float = 1.8) -> float:
        """地板由本曲底噪自校准：超过 lo×地板起判，hi× 地板满量程。"""
        base = max(f0[i] for i in bands)
        return ramp(raw, lo * base, hi * base)

    low_flux = max(fl[SUB], fl[KBODY])
    body_flux = fl[SBODY]
    snap_flux = fl[SNAP]
    met_flux = max(fl[MET], fl[AIR])
    # 双向物理必要条件（实测中位数）：kick 的低频必须远高于金属（4.6–5.7 vs ≤2.9）；
    # snare 的鼓腔不能远低于响弦（0.87–1.86），且低频不能压过金属（<3.0）；
    # hihat 的金属必须高于鼓腔（0.84–132）。这些比值跨曲风稳定，不用帧内份额。
    kick_low_met = ramp(low_flux / max(1e-6, met_flux), 1.5, 2.8)
    # 原声底鼓常与镲片同拍，met 被抬高；sub 强击帧按 sub/met 再给一条通路
    kick_sub_met = ramp(fl[SUB] / max(1e-6, met_flux), 0.8, 2.0)
    kick_low_met = max(kick_low_met, 0.85 * kick_sub_met)
    snare_body_snap = ramp(body_flux / max(1e-6, snap_flux), 0.5, 0.9)
    snare_not_kick = 1.0 - ramp(low_flux / max(1e-6, met_flux), 2.4, 3.4)
    hat_met_body = ramp(met_flux / max(1e-6, body_flux), 0.15, 0.40)
    low_ok = gate((SUB, KBODY), low_flux)
    body_ok = gate((SBODY, SNAP), max(fl[SBODY], fl[SNAP]))
    metal_ok = gate((MET, AIR), max(fl[MET], fl[AIR]))
    tom_ok = gate((LTOM, MTOM), max(fl[LTOM], fl[MTOM]))
    kick = low * low_ok * kick_low_met * (1.0 - 0.45 * metal * low_ok * 0.0)
    snare = (0.60 * body + 0.40 * snap + 0.20 * min(body, snap)) * body_ok \
        * (0.6 + 0.4 * noisy) * (0.85 + 0.15 * w_snap) * snare_body_snap * snare_not_kick
    hat = metal * metal_ok * hat_met_body * (0.85 + 0.15 * (w_met + w_air)) \
        * (1.0 - 0.25 * ramp(st[KBODY], 0.6, 1.0)) \
        * (1.0 - 0.4 * max(0.0, min(1.0, (decay_hi - 0.9) / 0.6)))
    # 通鼓独立证据：通鼓三带本身强，且「通鼓带强度 > kick_body / snare_snap 强度」
    # （用独立归一化强度比较，不用跨频段份额；不再乘 kick/snare/hat 的三重抑制）
    # 通鼓三带必须明显强于 kick_body 与 snare_snap 的独立强度（1.6× / 1.3×），
    # 但不再乘 kick/snare/hat 的三重抑制，过门里同拍也能检出
    tom_vs_kick = ramp(tom / max(1e-6, st[KBODY] + 0.1), 0.9, 1.3)
    tom_vs_snap = ramp(tom / max(1e-6, st[SNAP] + 0.1), 0.8, 1.2)
    tom = (tom * tom_ok * (0.85 + 0.15 * w_body) * tom_vs_kick * tom_vs_snap
           * (1.0 - 0.35 * max(0.0, min(1.0, tom_suppress))))
    if template_bonus:
        kick = _clip(kick + template_bonus.get("kick", 0.0))
        snare = _clip(snare + template_bonus.get("snare", 0.0))
        tom = _clip(tom + template_bonus.get("tom", 0.0))
        hat = _clip(hat + template_bonus.get("hat", 0.0))
    return Scores(_clip(kick), _clip(snare), _clip(tom), _clip(hat))


def tom_side(tom_bias: float) -> float:
    """通鼓侧倾方向：低通鼓（bias>0）向右，高通鼓向左。"""
    return -1.0 if tom_bias < 0 else 1.0
