"""voice_fx.py — 流式人声机器人调制器（16kHz 分块，跨块状态连续，无爆音）。

链路：环调 → 时变延迟梳状（金属腔体+颤音）→ 采样保持 → 小喇叭带通+tanh → 干湿混合。

相位/延迟缓冲/滤波器 zi 均为实例状态，chunk 边界只切输入不重置 → 无咔哒；
参数可热更新：`fx_params.json` 改动 0.5s 内生效（后台守护线程）。
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import numpy as np
from scipy.signal import butter, lfilter, lfilter_zi

RATE = 16000

FX_PRESETS: dict[str, dict[str, float]] = {
    # 原声直出（仍然过一遍链路，保证切换预设时状态不断裂）
    "clean": {"ring_freq": 0.0, "ring_depth": 0.0, "comb_ms": 0.0, "comb_feedback": 0.0,
              "vibrato_rate": 0.0, "vibrato_depth": 0.0, "crush_step": 1,
              "bp_low": 90.0, "bp_high": 7600.0, "drive": 1.0, "mix": 0.0},
    # EVE：灵动电子女声，轻环调 + 高频微颤 + 小腔体
    "eve_cute": {"ring_freq": 320.0, "ring_depth": 0.18, "comb_ms": 3.2, "comb_feedback": 0.22,
                 "vibrato_rate": 5.5, "vibrato_depth": 0.35, "crush_step": 1,
                 "bp_low": 220.0, "bp_high": 6500.0, "drive": 1.15, "mix": 0.75},
    # 经典铁皮机器人：中度环调 + 明显金属共振
    "walle_metal": {"ring_freq": 180.0, "ring_depth": 0.45, "comb_ms": 6.5, "comb_feedback": 0.45,
                    "vibrato_rate": 4.0, "vibrato_depth": 0.50, "crush_step": 1,
                    "bp_low": 150.0, "bp_high": 4200.0, "drive": 1.8, "mix": 0.90},
    # 掌上芯片宠物：高频载波 + 轻度颗粒感
    "pocket_bot": {"ring_freq": 700.0, "ring_depth": 0.30, "comb_ms": 2.0, "comb_feedback": 0.15,
                   "vibrato_rate": 8.0, "vibrato_depth": 0.25, "crush_step": 2,
                   "bp_low": 300.0, "bp_high": 6000.0, "drive": 1.3, "mix": 0.85},
    # 复古对讲机小喇叭：窄频响 + 微饱和
    "tiny_spk": {"ring_freq": 0.0, "ring_depth": 0.0, "comb_ms": 1.2, "comb_feedback": 0.10,
                 "vibrato_rate": 2.0, "vibrato_depth": 0.10, "crush_step": 1,
                 "bp_low": 380.0, "bp_high": 3400.0, "drive": 2.2, "mix": 0.95},
}


class RobotVoiceFX:
    """有状态流式处理器：`process(chunk)` 可任意分块调用。"""
    def __init__(self, preset: str = "eve_cute", rate: int = RATE,
                 params_path: str | Path | None = "fx_params.json") -> None:
        self.rate = int(rate)
        self.preset = preset if preset in FX_PRESETS else "eve_cute"
        self._params = dict(FX_PRESETS[self.preset])
        self._lock = threading.Lock()
        self._n = 0                       # 已处理样本总数 → 相位连续
        self._ring_phase = 0.0
        self._vib_phase = 0.0
        self._comb = np.zeros(max(8, int(0.06 * self.rate)), dtype=np.float32)
        self._comb_w = 0
        self._hold = 0.0
        self._hold_left = 0
        self._bp_key: tuple[float, float] = (0.0, 0.0)
        self._bp_b = np.array([1.0])
        self._bp_a = np.array([1.0])
        self._bp_zi = np.zeros(0, dtype=np.float64)
        self._path = Path(params_path) if params_path else None
        self._mtime = 0.0
        self._wake = threading.Event()
        self._stop = False
        self._apply_params(self._params, force=True)
        if self._path is not None:
            self._export()
            threading.Thread(target=self._watch, name="fx-params", daemon=True).start()

    # ---- 参数与热更新 ----

    def _apply_params(self, params: dict, *, force: bool = False) -> None:
        key = (float(params["bp_low"]), float(params["bp_high"]))
        if force or key != self._bp_key:
            lo = max(20.0, min(key[0], self.rate * 0.45))
            hi = max(lo * 1.2, min(key[1], self.rate * 0.48))
            self._bp_b, self._bp_a = butter(2, [lo, hi], btype="band", fs=self.rate)
            self._bp_key = (lo, hi)
            self._bp_zi = lfilter_zi(self._bp_b, self._bp_a) * 0.0
        with self._lock:
            self._params = dict(params)

    def set_preset(self, name: str) -> bool:
        if name not in FX_PRESETS:
            return False
        self.preset = name
        self._apply_params(FX_PRESETS[name])
        self._export()
        return True

    def params(self) -> dict:
        with self._lock:
            return dict(self._params)

    def _export(self) -> None:
        if self._path is None:
            return
        try:
            self._path.write_text(json.dumps(self.params(), indent=2))
            self._mtime = self._path.stat().st_mtime
        except OSError:
            pass

    def _watch(self) -> None:
        path = self._path
        if path is None:
            return
        while not self._stop:
            time.sleep(0.5)
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            if mtime <= self._mtime:
                continue
            self._mtime = mtime
            try:
                data = json.loads(path.read_text())
                merged = {**FX_PRESETS[self.preset], **{k: float(v) for k, v in data.items()
                                                       if k in FX_PRESETS[self.preset]}}
            except (OSError, ValueError, TypeError):
                continue
            self._apply_params(merged)

    def close(self) -> None:
        self._stop = True

    # ---- 处理 ----

    def process(self, chunk: np.ndarray) -> np.ndarray:
        x = np.asarray(chunk, dtype=np.float32).reshape(-1)
        if x.size == 0:
            return x
        p = self.params()
        n = x.size
        t = np.arange(n, dtype=np.float64) / self.rate   # 块内时间；相位状态跨块累加

        wet = x
        if p["ring_depth"] > 0.0 and p["ring_freq"] > 0.0:   # 1) 环形调制
            phase = self._ring_phase + 2.0 * np.pi * p["ring_freq"] * t
            wet = wet * (1.0 - p["ring_depth"]) + wet * np.sin(phase) * p["ring_depth"]
            self._ring_phase = float(phase[-1] + 2.0 * np.pi * p["ring_freq"] / self.rate) % (2.0 * np.pi)

        if p["comb_ms"] > 0.0:                              # 2) 时变延迟梳状
            wet = self._comb_filter(wet, p, t)
        if p["crush_step"] > 1:                             # 3) 采样保持
            wet = self._crush(wet, int(p["crush_step"]))

        wet, self._bp_zi = lfilter(self._bp_b, self._bp_a, wet, zi=self._bp_zi)  # 4) 带通
        mix = float(p["mix"])
        if mix <= 0.0:
            self._n += n
            return np.clip(x, -1.0, 1.0)
        wet = np.tanh(wet * float(p["drive"]))              # 5) 饱和 + 混合
        out = x * (1.0 - mix) + wet * mix
        self._n += n
        return np.clip(out, -1.0, 1.0).astype(np.float32)

    def _comb_filter(self, x: np.ndarray, p: dict, t: np.ndarray) -> np.ndarray:
        """分数延迟 + 反馈；vibrato 调制延迟长度，缓冲与写指针跨块保留。"""
        size = self._comb.size
        base = min(0.055, max(0.0005, float(p["comb_ms"]) / 1000.0)) * self.rate
        vib_amp = float(p["vibrato_depth"]) * 0.0015 * self.rate
        if p["vibrato_rate"] > 0.0 and vib_amp > 0.0:
            phase = self._vib_phase + 2.0 * np.pi * p["vibrato_rate"] * t
            delays = base + vib_amp * np.sin(phase)
            step = 2.0 * np.pi * p["vibrato_rate"] / self.rate
            self._vib_phase = float(phase[-1] + step) % (2.0 * np.pi)
        else:
            delays = np.full(x.size, base)
        fb, buf, w = float(p["comb_feedback"]), self._comb, self._comb_w
        out = np.empty_like(x)
        for i in range(x.size):
            d = max(1.0, min(size - 2.0, delays[i]))
            r = w - d
            i0 = int(np.floor(r))
            frac = r - i0
            a = buf[(i0 - 1) % size]
            b = buf[i0 % size]
            delayed = a + (b - a) * frac
            value = x[i] + fb * delayed
            buf[w % size] = value
            out[i] = value
            w = (w + 1) % size
        self._comb_w = w
        return out

    def _crush(self, x: np.ndarray, step: int) -> np.ndarray:
        step = max(1, step)
        out = np.empty_like(x)
        for i in range(x.size):
            if self._hold_left <= 0:
                self._hold = float(x[i])
                self._hold_left = step
            out[i] = self._hold
            self._hold_left -= 1
        return out
