"""motion/adtof/stream.py — ADTOF Frame_RNN 的流式滑窗（ONNX Runtime，完整 BiGRU）。

每 S 帧跑一次 206 帧窗口（历史 2.06 s），吐出新近可用帧的 4 类激活
（kick / snare / tom / hat；crash 丢弃）。端到端延迟 ≈ A*10 ms + 23 ms
（A=4、S=2 → ~63 ms，与 scripts/adtof_bench.py 的实测口径一致）。

前端带因果慢速 AGC（默认 2.5 s 时间常数、静音门不放大底噪），
使 Spotify 30 % 音量（rms≈0.005）与满幅输入的激活分布一致。
"""
from __future__ import annotations

import os
from collections import deque
from pathlib import Path

import numpy as np

from motion.adtof.features import FPS, N_BINS, SR, FeatureExtractor

CLASSES = ("kick", "snare", "tom", "hat")
ONNX_ENV = "ADTOF_ONNX"
DEFAULT_ONNX = Path.home() / ".reachy-mini" / "models" / "adtof_framernn_w206.onnx"
FALLBACK_ONNX = Path.home() / "Desktop" / "adtof_framernn_w206.onnx"
AGC_TARGET, AGC_TAU_S, AGC_MAX_GAIN, SILENCE_RMS = 0.17, 2.5, 40.0, 1e-4
# 满幅混音的 RMS 实测 ≈0.17（stems_edm/rock/funk 一致）；Spotify 30 % 音量 ≈ -24 dB
# 时只有 0.011，需要 ~16× 增益。特征前端是「线性滤波组 → log10(1+x)」，所以只要在
# 波形域把增益补到位，特征就与满幅输入等价；在 log 域做平移只会救低频、压坏高频。


def find_onnx(path: Path | None = None) -> Path | None:
    """权重探测（不抛异常）：显式参数 > ADTOF_ONNX > ~/.reachy-mini/models > Desktop 副本。"""
    candidates = [Path(path)] if path else []
    env = os.getenv(ONNX_ENV, "").strip()
    if env:
        candidates.append(Path(env).expanduser())
    candidates += [DEFAULT_ONNX, FALLBACK_ONNX]
    return next((c for c in candidates if c.is_file()), None)


def onnx_path(path: Path | None = None) -> Path:
    """权重统一路径：显式参数 > ADTOF_ONNX > ~/.reachy-mini/models > Desktop 副本。"""
    candidates = [Path(path)] if path else []
    env = os.getenv(ONNX_ENV, "").strip()
    if env:
        candidates.append(Path(env).expanduser())
    candidates += [DEFAULT_ONNX, FALLBACK_ONNX]
    for item in candidates:
        if item.exists():
            return item
    raise SystemExit(f"找不到 ADTOF ONNX 权重（可用 {ONNX_ENV} 指定）："
                     + ", ".join(str(c) for c in candidates))


class Resampler:
    """streamed 线性重采样（任意比），只保留插值所需的一个样本。"""

    def __init__(self, src: int, dst: int = SR) -> None:
        self.step = src / float(dst)
        self.pos = 0.0
        self._last = 0.0
        self._have = False

    def push(self, x: np.ndarray) -> np.ndarray:
        x = np.asarray(x, dtype=np.float32).ravel()
        if not self._have:
            if x.size == 0:
                return np.zeros(0, dtype=np.float32)
            self._last, self._have = float(x[0]), True
        data = np.concatenate((np.asarray([self._last], dtype=np.float32), x))
        count = max(0, int((data.size - 1 - self.pos) / self.step) + 1)
        if count <= 0:
            return np.zeros(0, dtype=np.float32)
        idx = self.pos + np.arange(count) * self.step
        out = np.interp(idx, np.arange(data.size), data).astype(np.float32)
        self.pos = idx[-1] + self.step - (data.size - 1)
        self._last = float(data[-1])
        return out


class Agc:
    """因果慢速电平归一化（波形域，只提升不衰减）。

    首个音频块直接作为 RMS 初值（避免开头 2.5 s 的收敛盲区）；静音门（rms<1e-4）
    保持增益 1，不放大纯底噪。
    """

    def __init__(self, rate: int = SR, target: float = AGC_TARGET,
                 tau_s: float = AGC_TAU_S, max_gain: float = AGC_MAX_GAIN,
                 peak_ceiling: float = 0.98) -> None:
        self.rate, self.tau_s, self.target = rate, tau_s, target
        self.max_gain, self.ceiling = max_gain, peak_ceiling
        self.rms: float | None = None
        self.gain = 1.0

    def apply(self, x: np.ndarray) -> np.ndarray:
        """逐块增益：alpha 按【块内样本数】折算，块大小变化也保持同一时间常数。"""
        if x.size == 0:
            return x
        alpha = 1.0 - np.exp(-x.size / (self.tau_s * self.rate))
        block = float(np.sqrt(np.mean(np.square(x))))
        self.rms = block if self.rms is None else self.rms + alpha * (block - self.rms)
        if self.rms < SILENCE_RMS:
            self.gain = 1.0
        else:
            self.gain = float(np.clip(self.target / self.rms, 1.0, self.max_gain))
        out = x * self.gain
        peak = float(np.max(np.abs(out))) if out.size else 0.0
        if peak > self.ceiling:                 # 软限幅：绝不把 >1.0 送进滤波组
            out = np.tanh(out / self.ceiling) * self.ceiling
        return out.astype(np.float32)


class AdtofStream:
    """44.1 kHz 单声道 → 4 类逐帧激活（流式、因果、可配 S/A）。"""

    def __init__(self, path: Path | None = None, *, window: int | None = None,
                 step: int | None = None, lookahead: int | None = None,
                 agc: bool = True) -> None:
        # 档位：默认 A4 S2（模型前瞻 40ms）；ADTOF_STEP=5 为低功耗档。
        # 窗口长度以 ONNX 输入形状为准（导出时固定），避免与权重不匹配。
        step = int(os.getenv("ADTOF_STEP", step or 2))
        lookahead = int(os.getenv("ADTOF_LOOKAHEAD", lookahead or 4))
        import onnxruntime as ort

        self.step, self.lookahead = step, lookahead
        self.features = FeatureExtractor()
        self.agc = Agc() if agc else None
        self.path = onnx_path(path)
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 1          # 与实时链一致：单线程
        self.session = ort.InferenceSession(str(self.path), opts,
                                            providers=["CPUExecutionProvider"])
        spec = self.session.get_inputs()[0]
        self.input_name = spec.name
        self.window = int(window or (spec.shape[1] if len(spec.shape) > 1 else 206))
        self._feats: deque[np.ndarray] = deque(maxlen=self.window)
        self._frame = 0                       # 已产出的特征帧数
        self._emitted = -1                    # 已吐出的最新激活帧号
        self._warm = False

    def warmup(self) -> float:
        """跑一次全零窗口，避免首帧尖峰；返回耗时（ms）。"""
        import time

        dummy = np.zeros((self.window, N_BINS, 1), dtype=np.float32)
        t0 = time.perf_counter()
        self._infer(dummy)
        self._warm = True
        return (time.perf_counter() - t0) * 1000.0

    def _infer(self, window: np.ndarray) -> np.ndarray:
        out = self.session.run(None, {self.input_name: window[None]})
        return np.asarray(out[0], dtype=np.float32)[0]

    def push(self, audio44k: np.ndarray) -> list[tuple[int, np.ndarray]]:
        """喂 44.1 kHz 单声道，返回 [(帧号, 4 类激活), ...]。"""
        if self.agc is not None:
            audio44k = self.agc.apply(audio44k)
        feats = self.features.push(audio44k)
        out: list[tuple[int, np.ndarray]] = []
        for row in feats:
            self._feats.append(row)
            self._frame += 1
            if len(self._feats) < self.window:
                continue
            newest = self._frame - 1
            if (newest - (self.window - 1)) % self.step:
                continue
            acts = self._infer(np.stack(self._feats)[:, :, None])
            last = newest - self.lookahead
            first = last - self.step + 1
            for frame in range(max(0, first), last + 1):
                pos = self.window - 1 - (newest - frame)
                if 0 <= pos < self.window and frame > self._emitted:
                    out.append((frame, acts[pos, :4]))
                    self._emitted = frame
        return out

    @property
    def latency_ms(self) -> float:
        """端到端：模型前瞻 A 帧 + STFT 半窗 + 峰选合并(post_max+combine 3 帧)。"""
        return round(self.lookahead * 1000.0 / FPS + 1000.0 * (self.features.half / SR)
                     + 30.0, 1)
