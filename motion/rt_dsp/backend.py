"""motion/rt_dsp/backend.py — Stage 2 + Stage 3：可替换的激活后端。

ActivationBackend 只吃「纯净打击乐幅度谱 X_P」出 [O_kick, O_snare]，不碰采集、
不碰下游动作。默认 SubbandFluxBackend = 对数压缩 + 分频带半波整流 flux
（Bello 2005）+ 抗误触门控；后续接单帧在线 NMF / ONNX 模型只需实现同一协议。
"""
from __future__ import annotations

from typing import Protocol

import numpy as np

from motion.rt_dsp.config import EPS, OnsetConfig

# 判定台账的诊断列顺序（CSV 与调试台共用）
DIAG_KEYS = ("d_kick", "d_wire", "r_low", "g_kick", "g_click", "body_share",
             "flat_hi", "level_gate", "g_snare")


class ActivationBackend(Protocol):
    """X_P(t) → (O_kick, O_snare)。实现需自持帧间状态，且 reset() 可清空。"""

    def activations(self, perc: np.ndarray) -> tuple[float, float]: ...

    def reset(self) -> None: ...


def spectral_flatness(power: np.ndarray) -> float:
    """几何均值 / 算术均值 ∈ 0..1：噪声型瞬态接近 1，窄带谐波接近 0。"""
    mean = float(power.mean()) if power.size else 0.0
    if mean <= 1e-12:
        return 0.0
    return float(np.exp(np.log(power + 1e-12).mean()) / mean)


def _ramp(x: float, lo: float, hi: float) -> float:
    return min(1.0, max(0.0, (x - lo) / (hi - lo))) if hi > lo else float(x >= lo)


class SubbandFluxBackend:
    def __init__(self, cfg: OnsetConfig) -> None:
        self.cfg = cfg
        self._kick = cfg.band_bins(cfg.kick_band)
        self._ref = cfg.band_bins(cfg.kick_ref_band)
        self._body = cfg.band_bins(cfg.body_band)
        self._wire = cfg.band_bins(cfg.wire_band)
        self._flat = cfg.band_bins(cfg.flat_band)
        self._click = cfg.band_bins(cfg.click_band)
        self._prev: np.ndarray | None = None
        self._work = np.zeros(cfg.n_bins, dtype=np.float32)
        self._dead = np.zeros(cfg.n_bins, dtype=bool)
        self._decay = float(np.exp(-cfg.hop_s / max(1e-3, cfg.level_tau_s)))
        self._peak = np.zeros(3, dtype=np.float64)   # kick/body/wire 能量峰保持
        self._prev_snare = 0.0                       # 使 snare 需连续两帧成立
        # P1 尺度归一：kick 4 bin / 鼓腔 7 bin / 响弦 180 bin，求和量级差 √(7·180)≈35×；
        # 统一取「带内每 bin 均值」后两条激活轴才可比，delta 才能共用一套语义
        self._n_kick = float(self._kick.stop - self._kick.start)
        self._n_body = float(self._body.stop - self._body.start)
        self._n_wire = float(self._wire.stop - self._wire.start)
        self._n_click = float(self._click.stop - self._click.start)
        self.r_low = 0.0      # 打击乐低频比（诊断）
        self.flat_hi = 0.0    # 高频谱平坦度（诊断）
        self.body_share = 0.0 # 鼓腔/响弦能量比（诊断）
        self.gate_kick = 1.0  # 低频主导度门（诊断）
        self.gate_click = 1.0 # 鼓槌点击协同门（诊断）
        self.d_click = 0.0
        self.gate_flat = 1.0  # 高频平坦度门（诊断）
        self.gate_level = 1.0 # 能量级一致性门（诊断）
        self.gate_low = 1.0   # 反向低频主导度门（诊断）
        self.gate_snare = 1.0 # snare 各门乘积（诊断）
        self.d_kick = 0.0     # 门控前的原始激活（诊断：判断是带外还是被门控吃掉）
        self.d_wire = 0.0
        self.diag: tuple[float, ...] = (0.0,) * len(DIAG_KEYS)

    def retune(self) -> None:
        """频段被自校准改动后重算切片与归一化因子（不动帧间状态）。"""
        cfg = self.cfg
        self._kick = cfg.band_bins(cfg.kick_band)
        self._wire = cfg.band_bins(cfg.wire_band)
        self._body = cfg.band_bins(cfg.body_band)
        self._flat = cfg.band_bins(cfg.flat_band)
        self._n_kick = float(self._kick.stop - self._kick.start)
        self._n_wire = float(self._wire.stop - self._wire.start)
        self._n_body = float(self._body.stop - self._body.start)

    def reset(self) -> None:
        self._prev = None
        self._peak[:] = 0.0
        self._prev_snare = 0.0

    def _spectral_gate(self, perc: np.ndarray) -> np.ndarray:
        """帧内相对谱门：把远低于峰值的泄漏/底噪 bin 归零，避免对数域伪通量。"""
        np.copyto(self._work, perc)
        peak = float(perc.max())
        if peak > 0.0:
            np.less_equal(perc, self.cfg.rel_floor * peak, out=self._dead)
            self._work[self._dead] = 0.0
        return self._work

    def activations(self, perc_in: np.ndarray) -> tuple[float, float]:
        cfg = self.cfg
        perc = self._spectral_gate(perc_in)
        y = np.log1p(cfg.gamma * perc)              # 压缩：副歌不压主歌
        prev = self._prev
        self._prev = y
        if prev is None:                            # 首帧无前值：不出激活
            return 0.0, 0.0
        dy = y - prev
        np.maximum(dy, 0.0, out=dy)                 # 正半波通量
        d_kick = self.d_kick = float(dy[self._kick].sum()) / self._n_kick
        d_body = float(dy[self._body].sum()) / self._n_body
        d_wire = self.d_wire = float(dy[self._wire].sum()) / self._n_wire
        d_click = self.d_click = float(dy[self._click].sum()) / self._n_click
        # 能量级一致性：近零帧的 log 通量会虚高，用近期峰值比压掉
        e_kick = float(perc[self._kick].sum())
        e_body = float(perc[self._body].sum())
        e_wire = float(perc[self._wire].sum())
        self._peak *= self._decay
        level = self._peak.copy()
        self.gate_level = 1.0 if level[2] <= 0 else min(
            _ramp(e_wire / (level[2] + EPS), *cfg.level_gate),
            _ramp(e_body / (level[1] + EPS), *cfg.level_gate) if level[1] > 0 else 1.0)
        gate_snare = self.gate_level
        np.maximum(self._peak, (e_kick, e_body, e_wire), out=self._peak)
        # 低频比 = 打击乐谱 40–110Hz / 110–350Hz（幅度，与响度无关）
        self.r_low = (float(perc[self._kick].sum())
                      / (float(perc[self._ref].sum()) + EPS))
        # Kick：低频软加权 × (锤头协同 OR 低频比正常)
        #   纯 808 正弦：无 1.5–4kHz 锤头 且 R_low 高达 10–25（只有低频）→ 被压掉；
        #   软攻击真 kick：无锤头但 R_low≈1–2（有中低频body）→ 放行。
        lo, hi = cfg.kick_gate
        self.gate_kick = _ramp(self.r_low, lo, hi)
        # 锤头门只在低频「过纯」（R_low 高=没有中低频 body）时才压到下限，
        # 软攻击真 kick 的 R_low 在 0.5–2，照常放行。
        floor = 1.0 - (1.0 - cfg.click_floor) * _ramp(self.r_low, *cfg.click_floor_r)
        self.gate_click = (floor + (1.0 - floor)
                           * _ramp(d_click / (d_kick + EPS), *cfg.click_gate))
        kick = d_kick * self.gate_kick * self.gate_click
        # Snare：鼓腔 + 响弦双频段协同（hf 单独存在只是 hi-hat）
        self.body_share = min(e_body / (e_wire + EPS), 999.0)   # 响弦空带时钳位，别爆表
        flat_power = perc_in[self._flat] ** 2      # 平坦度用未门控谱：硬零会毁掉几何均值
        self.flat_hi = spectral_flatness(flat_power)
        gate = _ramp(self.body_share, *cfg.body_share_gate)
        # 平坦度只在响弦区真有内容时判定（空带 → 中性，且此刻 d_wire 必为 0）
        self.gate_flat = (_ramp(self.flat_hi, *cfg.flat_gate)
                          if float(flat_power.max()) > 0.0 else 1.0)
        gate *= self.gate_flat
        gate *= gate_snare
        # 低频主导度：1/(1+R_low)。底鼓锤头咔哒时低频占绝对优势 → 压低 snare；
        # 军鼓/军鼓叠底鼓时低频被中高频分担 → 放行。
        gate *= _ramp(1.0 / (1.0 + self.r_low), *cfg.low_dom_gate)
        self.gate_low = _ramp(1.0 / (1.0 + self.r_low), *cfg.low_dom_gate)
        snare = (d_body * d_wire) ** 0.5 * gate if d_body > 0.0 and d_wire > 0.0 else 0.0
        # 持续门：鼓腔+响弦要连响两帧才算军鼓（底鼓锤头/镲片瞬态只占一帧）
        snare, self._prev_snare = min(snare, self._prev_snare), snare
        self.gate_snare = gate * self.gate_low
        self.diag = (d_kick, self.d_wire, self.r_low, self.gate_kick, self.gate_click,
                     self.body_share, self.flat_hi, self.gate_level, self.gate_snare)
        return kick, snare
