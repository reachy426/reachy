"""motion/hit_motion.py — L6 打击动作：非对称快起慢落 + BPM 自适应 release。

起音 12–25ms（够脆），回落时长随当前拍长缩放：kick 0.40·T_beat（110–210ms），
snare 0.45（130–230），tom 0.32（95–170），hihat 固定 65ms。军鼓 1.8s 冷却期内
只给 35% 的轻点缀，避免连抽狂甩又不断拍。tom 按高低通鼓决定侧倾方向。
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from motion.safety import ANTENNA_LIMIT, clamp_sym, stewart_clamp

ATK = {"kick": 0.025, "snare": 0.020, "tom": 0.020, "hat": 0.012}
REL = {"kick": (0.40, 0.110, 0.210), "snare": (0.45, 0.130, 0.230),
       "tom": (0.32, 0.095, 0.170), "hat": (0.0, 0.065, 0.065)}
# (pitch, yaw, roll, antenna) 满力度基准幅度，度
AMP = {"kick": (14.0, 0.0, 6.0, 11.0), "snare": (0.0, 12.0, 14.0, 13.0),
       "tom": (-3.0, 0.0, 11.0, 0.0), "hat": (0.0, 0.0, 0.0, 8.0)}
MICRO = (0.0, 4.0, 5.0, 6.0)     # snare 冷却期轻点缀
SNARE_COOLDOWN = 1.8
STRONG_BEAT = 1.15


@dataclass
class _Hit:
    t: float
    atk: float
    rel: float
    pitch: float
    yaw: float
    roll: float
    ant: float
    scale: float


class HitMotion:
    def __init__(self) -> None:
        self._hits: list[_Hit] = []
        self._flip = 1.0
        self._last_snare = -1e9
        self._body_at = -1e9
        self._body_amp = 0.0
        self._bpm = 0.0

    def _release(self, drum: str) -> float:
        coef, lo, hi = REL[drum]
        if coef <= 0.0:
            return hi
        period = 60.0 / self._bpm if self._bpm > 0 else 0.5
        return min(hi, max(lo, coef * period))

    def note(self, features, now: float, *, bpm: float = 0.0, beat_phase: float = 1.0,
             tom_bias: float = 0.0, hh_gain: float = 1.0) -> None:
        self._bpm = bpm or self._bpm
        boost = STRONG_BEAT if beat_phase <= 0.12 else 1.0
        for drum in ("kick", "snare", "tom", "hat"):
            velocity = float(getattr(features, drum, 0.0))
            if velocity <= 0.0:
                continue
            amp = AMP[drum]
            scale = velocity * boost
            if drum == "snare" and now - self._last_snare < SNARE_COOLDOWN:
                amp, scale = MICRO, min(scale, 0.35)
            elif drum == "snare":
                self._last_snare = now
            if drum == "kick":
                self._flip = -self._flip
                self._body_at, self._body_amp = now, 6.0 * scale
            roll_sign = self._flip if drum == "kick" else 1.0
            if drum == "tom":
                roll_sign = -1.0 if tom_bias < 0 else 1.0
            ant = amp[3] * (hh_gain if drum == "hat" else 1.0)
            self._hits.append(_Hit(
                now, ATK[drum], self._release(drum),
                math.radians(amp[0]) * scale, math.radians(amp[1]) * scale * self._flip,
                math.radians(amp[2]) * scale * roll_sign, math.radians(ant) * scale, scale))
        self._hits = self._hits[-16:]

    def _env(self, hit: _Hit, now: float) -> float:
        age = now - hit.t
        if age < 0.0 or age > hit.atk + hit.rel:
            return 0.0
        if age < hit.atk:
            return age / max(1e-9, hit.atk)
        return math.exp(-(age - hit.atk) / max(1e-9, hit.rel / 2.4))

    def pose(self, now: float) -> tuple[float, float, float, float, float]:
        pitch = yaw = roll = right = left = 0.0
        for hit in self._hits:
            env = self._env(hit, now)
            if env <= 0.0:
                continue
            pitch += hit.pitch * env
            yaw += hit.yaw * env
            roll += hit.roll * env
            right += hit.ant * env
            left += hit.ant * env
        pitch, roll = stewart_clamp(pitch, roll)
        return (pitch, clamp_sym(yaw, math.radians(15)),
                roll, clamp_sym(right, ANTENNA_LIMIT), clamp_sym(left, ANTENNA_LIMIT))

    def body(self, now: float) -> float:
        age = now - self._body_at
        if age < 0.0 or age > 0.30:
            return 0.0
        return math.radians(self._body_amp) * math.exp(-age / 0.12)
