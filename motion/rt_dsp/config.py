"""motion/rt_dsp/config.py — 实时 Kick/Snare 检测器的全部可调参数（单一收口点）。

所有频段用 Hz 表达，bin 索引按实际采样率折算：48k/2048 下 23.4 Hz/bin。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

EPS = 1e-9


@dataclass
class OnsetConfig:
    rate: int = 48000
    n_fft: int = 2048          # 48k 下 23.4 Hz/bin，保住底鼓低频分辨力
    hop: int = 256             # 5.33 ms @48k
    l_time: int = 11           # 因果 HPSS 时间中值窗（只用过去帧）
    l_stride: int = 3          # 抽帧步长：l_time×l_stride = 覆盖时长（11×3 ≈ 176ms）
    l_freq: int = 15           # 频率邻域中值窗
    gamma: float = 50.0        # ln(1 + gamma * X_P) 动态压缩
    rel_floor: float = 1e-2    # 谱门：低于帧峰 -40dB 的 bin 归零（滤泄漏/底噪）
    # 频段（Hz）
    kick_band: tuple[float, float] = (40.0, 110.0)
    kick_ref_band: tuple[float, float] = (110.0, 350.0)   # 贝斯误触参照
    body_band: tuple[float, float] = (150.0, 300.0)       # 军鼓腔体
    wire_band: tuple[float, float] = (1800.0, 6000.0)     # 响弦
    flat_band: tuple[float, float] = (2000.0, 6000.0)     # 谱平坦度检测区
    # 门控
    kick_gate: tuple[float, float] = (0.5, 1.0)       # R_low 低于下限 → kick 归零
    body_share_gate: tuple[float, float] = (0.01, 0.08)  # 鼓腔/响弦能量比（踩镲 ≈ 0）
    flat_gate: tuple[float, float] = (0.02, 0.18)          # 平坦度软门限
    level_gate: tuple[float, float] = (0.02, 0.08)         # 帧能量 / 近期峰值（滤近零伪通量）
    level_tau_s: float = 0.5
    low_dom_gate: tuple[float, float] = (0.60, 0.75)  # 1/(1+R_low)：低频主导=底鼓锤头
    # Stage 4 峰值拾取
    alpha: float = 2.0
    window_s: float = 0.4
    beta: float = 3.0          # MAD 项：宽带噪声的抖动抬升门限
    delta_kick: float = 1.3    # 每 bin 均值 flux 的绝对底噪保护（P1 归一后与 snare 同量级）
    delta_snare: float = 0.3
    floor_gain: float = 0.20   # 相对底噪：thr += floor_gain * 近期峰值水平
    ref_tau_s: float = 3.0     # 近期峰值水平的衰减时间常数
    rearm_ratio: float = 0.35  # 迟滞重武装：O 跌回上次峰值的此比例才允许再点火
    refractory_kick_s: float = 0.100
    refractory_snare_s: float = 0.085
    warmup_frames: int = 16    # 冷启动不判峰（≈85 ms）
    reject_min_ratio: float = 0.5   # 近失遥测：候选峰值 ≥ 该比例的阈值才记录
    reject_gap_s: float = 0.06      # 同类近失最小间隔（限流到 ≤16/s）
    kinds: tuple[str, str] = field(default=("kick", "snare"))

    def __post_init__(self) -> None:
        if self.hop > self.n_fft:
            raise ValueError("hop 不能大于 n_fft")
        if self.l_time < 3 or self.l_freq < 3:
            raise ValueError("HPSS 中值窗至少 3 帧/bin")

    @property
    def l_span(self) -> int:
        """HPSS 谐波背景实际覆盖的帧数（含抽帧）。"""
        return self.l_time * self.l_stride

    @property
    def n_bins(self) -> int:
        return self.n_fft // 2 + 1

    @property
    def hop_s(self) -> float:
        return self.hop / float(self.rate)

    @property
    def window_frames(self) -> int:
        return max(8, round(self.window_s / self.hop_s))

    def band_bins(self, band: tuple[float, float]) -> slice:
        """Hz 频段 → rfft bin 切片（空频段退化为 1 个 bin，绝不返回空切片）。"""
        lo, hi = band
        start = max(1, math.floor(lo * self.n_fft / self.rate))
        stop = math.ceil(hi * self.n_fft / self.rate)
        stop = min(self.n_fft // 2, max(start + 1, stop))
        return slice(start, stop)
