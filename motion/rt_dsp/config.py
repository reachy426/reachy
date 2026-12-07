"""motion/rt_dsp/config.py — 实时 Kick/Snare 检测器的全部可调参数（单一收口点）。

所有频段用 Hz 表达，bin 索引按实际采样率折算：48k/2048 下 23.4 Hz/bin。
"""
from __future__ import annotations

import math
import os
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
    click_band: tuple[float, float] = (1500.0, 4000.0)    # 鼓槌点击：纯 808 正弦在此区近乎零
    kick_ref_band: tuple[float, float] = (110.0, 350.0)   # 贝斯误触参照
    body_band: tuple[float, float] = (150.0, 300.0)       # 军鼓腔体
    wire_band: tuple[float, float] = (1800.0, 6000.0)     # 响弦
    flat_band: tuple[float, float] = (2000.0, 6000.0)     # 谱平坦度检测区
    # 门控
    kick_gate: tuple[float, float] = (0.35, 0.8)      # 低频存在性（软加权）
    click_gate: tuple[float, float] = (0.004, 0.015)  # d_click/d_kick 软衰减（808 滑音 ≈ 0）
    click_floor: float = 0.2                          # 锤头门下限（只在低频过于「纯」时启用）
    click_floor_r: tuple[float, float] = (3.0, 6.0)   # R_low 高于此区间才把下限压到 click_floor
                                                      # 真 kick R_low≈0.5–2（放行），纯正弦低音 5–25（压掉）
    body_share_gate: tuple[float, float] = (0.01, 0.08)  # 鼓腔/响弦能量比（踩镲 ≈ 0）
    flat_gate: tuple[float, float] = (0.02, 0.18)          # 平坦度软门限
    level_gate: tuple[float, float] = (0.02, 0.08)         # 帧能量 / 近期峰值（滤近零伪通量）
    level_tau_s: float = 0.5
    low_dom_gate: tuple[float, float] = (0.60, 0.75)  # 1/(1+R_low)：低频主导=底鼓锤头
    # Stage 4 峰值拾取
    alpha: float = 2.0
    window_s: float = 0.4
    beta: float = 3.0          # MAD 项：宽带噪声的抖动抬升门限
    delta_kick: float = 1.3    # 每 bin 均值 flux 的绝对底噪保护（1.0 会让纯 snare 轨冒出 kick）
    delta_snare: float = 0.3
    floor_gain: float = 0.20   # 相对底噪：thr += floor_gain * 近期峰值水平
    ref_tau_s: float = 3.0     # 力度归一用的近期峰值保持衰减常数
    floor_window_s: float = 1.5    # 门限底噪窗：取该窗 O 的 P85（本曲自适应）
    floor_q: float = 85.0
    rearm_ratio: float = 0.35  # 迟滞重武装：O 跌回上次峰值的此比例才允许再点火
    refractory_kick_s: float = 0.070
    refractory_snare_s: float = 0.080
    warmup_frames: int = 16    # 冷启动不判峰（≈85 ms）
    shadow_ms: float = 200.0        # 尾音窗：距上一击此窗内的检出必须带新锤头证据
    shadow_click_min: float = 0.05  # d_click/d_kick 下限：尾音实测恒为 0，真实起音中位 0.34
    guard_ms: float = 200.0         # 阴影窗：距上一击在此窗内的候选必须更强才允许点火
    guard_ratio: float = 0.6        # kick 阴影窗比值：≥ 该比例 × 上一击峰值才放行
                                    # （snare 关闭：军鼓滚奏/加花密集且都是真实击打）
    reject_min_ratio: float = 0.5   # 近失遥测：候选峰值 ≥ 该比例的阈值才记录
    reject_gap_s: float = 0.06      # 同类近失最小间隔（限流到 ≤16/s）
    merge_kick_ms: float = 70.0     # kick 合并窗（±）：要放过 100ms 级的密集 kick 滚奏
    merge_snare_ms: float = 100.0   # snare 合并窗（±）：要放过 100ms 级的 16 分滚奏
    autocal: bool = False           # 开场自动校准频段（实测对本类流行素材有害：会把 kick 带
                                    # 校准到更响的 808 上，30–75Hz，反而漏掉真 kick）
    calib_frames: int = 1500        # 校准窗口（≈8s @ hop 256）
    kinds: tuple[str, str] = field(default=("kick", "snare"))

    def __post_init__(self) -> None:
        if self.hop > self.n_fft:
            raise ValueError("hop 不能大于 n_fft")
        if self.l_time < 3 or self.l_freq < 3:
            raise ValueError("HPSS 中值窗至少 3 帧/bin")

    def shadow_ratio(self, kind: str) -> float:
        """阴影窗比值；0 表示该件不做阴影抑制。"""
        return self.guard_ratio if kind == "kick" else 0.0

    def merge_ms(self, kind: str) -> float:
        return self.merge_snare_ms if kind == "snare" else self.merge_kick_ms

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


# 现场调参用的环境变量（不改代码即可压 808 误触 / 调灵敏度）
ENV_FIELDS = {
    "ONSET_CLICK_FLOOR": ("click_floor", float),
    "ONSET_AUTOCAL": ("autocal", lambda v: v.lower() in ("1", "true", "yes", "on")),
    "ONSET_DELTA_KICK": ("delta_kick", float),
    "ONSET_DELTA_SNARE": ("delta_snare", float),
    "ONSET_FLOOR_GAIN": ("floor_gain", float),
    "ONSET_REARM": ("rearm_ratio", float),
    "ONSET_STRIDE": ("l_stride", int),
}


def from_env() -> OnsetConfig:
    """默认配置 + ONSET_* 环境变量覆盖。"""
    overrides: dict[str, float] = {}
    for name, (attr, cast) in ENV_FIELDS.items():
        raw = os.getenv(name, "").strip()
        if not raw:
            continue
        try:
            overrides[attr] = cast(raw)
        except ValueError:
            print(f"[ONSET] 忽略非法 {name}={raw!r}", flush=True)
    return OnsetConfig(**overrides)
