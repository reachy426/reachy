"""motion/hit_motion.py — L6 打击动作：非对称快起慢落 + BPM 自适应 release。

锁相后（BeatPLL.locked）头部主磕头改由预测时钟驱动：提前 MOTION_LEAD_MS 起势，
用整个提前量当起音时间，最低点/折返瞬间精确落在预测拍点上；天线仍吃实时
hat/tom/kick/snare 事件保留切分与加花。未锁相时完全退回原被动响应。

起音 12–25ms（够脆），回落时长随当前拍长缩放：kick 0.40·T_beat（110–210ms），
snare 0.45（130–230），tom 0.32（95–170），hihat 固定 65ms。军鼓 1.8s 冷却期内
只给 35% 的轻点缀，避免连抽狂甩又不断拍。tom 按高低通鼓决定侧倾方向。
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from motion.beat_pll import lead_ms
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
# 预测磕头：小幅干脆下压 + 弹性回弹（比被动 kick 更短、更省爬升行程）
PRED_PITCH, PRED_ROLL = 12.0, 5.0
PRED_REL = 0.085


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
    head: bool = True          # False = 只走天线/机身（头部由预测器接管）


class HitMotion:
    def __init__(self, pll=None) -> None:
        self.pll = pll
        self._pred_at = -1e9      # 已排程的预测拍时刻（防同一拍重复起势）
        self._pred_beat = 0.0
        self._hits: list[_Hit] = []
        self._flip = 1.0
        self._last_snare = -1e9
        self._body_at = -1e9
        self._body_amp = 0.0
        self._bpm = 0.0

    @property
    def predicted(self) -> bool:
        """锁相后头部改由预测时钟驱动（部位掩码在 mixer 出口统一裁）。"""
        return self.pll is not None and self.pll.locked

    def _schedule_predicted(self, now: float) -> None:
        """在预测拍点前 lead_ms 排一次下磕；起音时长 = lead，谷点落在拍点上。"""
        pll = self.pll
        if pll is None:
            return
        beat = pll.next_beat_time
        if beat <= 0.0 or beat == self._pred_beat or now < 0.0:
            return
        lead = min(0.30, max(0.0, lead_ms() / 1000.0))
        fire = beat - lead
        if now < fire or now - fire > 0.20:      # 还没到起势点 / 已过窗口
            return
        self._pred_beat = beat
        atk = lead if lead >= 0.02 else ATK["kick"]
        if beat - atk < self._pred_at + 0.02:     # 与上一拍过近（半频折叠）
            return
        self._pred_at = beat
        self._hits.append(_Hit(beat - atk, atk, PRED_REL,
                               math.radians(PRED_PITCH), 0.0,
                               math.radians(PRED_ROLL * self._flip), 0.0, 1.0))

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
            # 锁相后头部主律动由预测器负责：被动 kick/snare 只留天线与机身
            head = not (self.predicted and drum in ("kick", "snare"))
            self._hits.append(_Hit(
                now, ATK[drum], self._release(drum),
                math.radians(amp[0]) * scale, math.radians(amp[1]) * scale * self._flip,
                math.radians(amp[2]) * scale * roll_sign, math.radians(ant) * scale, scale,
                head))
        self._hits = self._hits[-16:]

    def _env(self, hit: _Hit, now: float) -> float:
        age = now - hit.t
        if age < 0.0 or age > hit.atk + hit.rel:
            return 0.0
        if age < hit.atk:
            return age / max(1e-9, hit.atk)
        return math.exp(-(age - hit.atk) / max(1e-9, hit.rel / 2.4))

    def pose(self, now: float) -> tuple[float, float, float, float, float]:
        if self.predicted:
            self._schedule_predicted(now)
        pitch = yaw = roll = right = left = 0.0
        for hit in self._hits:
            env = self._env(hit, now)
            if env <= 0.0:
                continue
            if hit.head:
                pitch += hit.pitch * env
                yaw += hit.yaw * env
                roll += hit.roll * env
            right += hit.ant * env
            left += hit.ant * env
        pitch, roll = stewart_clamp(pitch, roll)
        return (pitch, clamp_sym(yaw, math.radians(15)),
                roll, clamp_sym(right, ANTENNA_LIMIT), clamp_sym(left, ANTENNA_LIMIT))

    def reset(self) -> None:
        """切歌/暂停：清掉在飞的打击与预测排程。"""
        self._hits.clear()
        self._pred_at, self._pred_beat = -1e9, 0.0

    def body(self, now: float) -> float:
        age = now - self._body_at
        if age < 0.0 or age > 0.30:
            return 0.0
        return math.radians(self._body_amp) * math.exp(-age / 0.12)
