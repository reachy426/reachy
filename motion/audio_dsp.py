"""motion/audio_dsp.py — legacy 鼓件感知（8 母类 × 6 窄频段，纯 numpy）。

DRUM_ENGINE=v2 时切到 motion/drums.py 的 spectral→onsets→classify 新链路。
"""
from __future__ import annotations

import math
from collections import deque

import numpy as np

from motion import drum_debug_bus as debug
from motion.drum_events import Features  # 统一数据结构（legacy 与 v2 共用）
from motion.drum_profiles import profile_for
from motion.drums import DrumEngine
from motion.onset_engine import OnsetEngine

SAMPLE_RATE = 16000
LOW_N, HIGH_N = 1024, 256
LOW_WIN = int(SAMPLE_RATE * 0.03)          # 480 采样 = 30ms
ATTACK, RELEASE = 0.65, 0.12               # 仅 low_flux 用
LOW_BAND, BLACKHOLE_BAND = (80.0, 350.0), (60.0, 150.0)   # 兼容旧构造参数
BASE_A, BASE_EPS, RATIO_CAP = 0.02, 1e-6, 6.0  # 慢基线 / 下限 / 突刺比钳位
RISE_MIN, PEAK_DECAY = 0.35, 0.98          # 增长率门槛（稳态长音不点火）/ 峰值衰减
FLAT = (0.05, 0.16)                        # 高频谱平坦度软门限
BODY_MIN = 0.35                            # 军鼓必须有的鼓腔支撑
FIRE, REARM = 0.30, 0.45                   # 峰值点火门槛 / 回武装比例
SHARE = {"kick": 0.10, "tom": 0.20, "snare_body": 0.04,
         "kick_click": 0.02, "snare_snap": 0.03}
SILENT_FLOOR, PAUSE_SEC = 0.004, 1.5
from config import config as _cfg


def _bins(lo: float, hi: float, n_fft: int) -> tuple[int, int]:
    step = SAMPLE_RATE / n_fft
    return max(1, int(lo / step)), min(n_fft // 2, max(2, math.ceil(hi / step)))


class _Band:
    def __init__(self, lo: float, hi: float, n_fft: int, thr: float) -> None:
        self.sl = slice(*_bins(lo, hi, n_fft))
        self.thr = thr
        self.energy = self.prev_energy = 0.0
        self.base = self.flux = self.rise = self.peak = 0.0
        self._prev: np.ndarray | None = None

    def update(self, mag: np.ndarray, power: np.ndarray) -> float:
        cur, p = mag[self.sl], power[self.sl]
        energy = float(p.sum())
        self.energy = energy
        self.flux = 0.0 if self._prev is None else float(
            np.maximum(0.0, cur - self._prev).sum())
        self._prev = cur.copy()
        # 帧间增长率：稳态长音 ≈0，起音瞬间接近 1
        self.rise = min(1.0, max(0.0, energy / max(BASE_EPS, self.prev_energy) - 1.0))
        self.prev_energy = energy
        if self.base <= 0.0:                        # 首帧取基线，其后才判突刺
            self.base = max(energy, BASE_EPS)
            return 0.0
        ratio = min(RATIO_CAP, energy / self.base)
        self.base += BASE_A * (energy - self.base)
        raw = max(0.0, ratio - self.thr) if self.rise >= RISE_MIN else 0.0
        self.peak = max(raw, self.peak * PEAK_DECAY)        # 各鼓件自有峰值
        return min(1.0, raw / self.peak) if self.peak > 1e-9 else 0.0

    def shared(self, name: str, group: float) -> bool:
        return self.energy >= SHARE.get(name, 0.0) * group


class _Peak:
    def __init__(self, dead: float) -> None:
        self.dead = dead
        self.at, self.peak, self.last = -1e9, 0.0, 0.0
        self.armed = True

    def fire(self, value: float, now: float) -> float:
        if not self.armed:
            if value <= self.last * REARM:
                self.peak, self.armed = 0.0, True
            return 0.0
        if now - self.at < self.dead:               # 死区：拖尾全部归 0
            self.peak = 0.0
            return 0.0
        if value > self.peak:                       # 仍在爬升：只记峰
            self.peak = value
            return 0.0
        out = self.peak if self.peak >= FIRE else 0.0
        if out:
            self.at, self.last, self.armed, self.peak = now, out, False, 0.0
        else:
            self.peak = value
        return out


class AudioDsp:
    def __init__(self, low_band: tuple[float, float] = LOW_BAND, *, rate: int = SAMPLE_RATE,
                 engine: str | None = None) -> None:
        mode = (engine or _cfg.drum_engine).strip().lower()
        self._v2 = DrumEngine(rate) if mode == "v2" else None
        # rt = 48k 因果 HPSS 检测（motion/rt_dsp），16k 帧只供音量/张力/低频脉动
        self._rt = OnsetEngine(rate) if mode == "rt" else None
        self._low_win = np.hanning(LOW_N)[:LOW_WIN].copy()
        self._high_win = np.hanning(HIGH_N)
        self.low_band = low_band
        self.genre = ""
        self._seq = 0
        self._flux = 0.0
        self._agc: deque[float] = deque(maxlen=512)
        self._last_loud = 0.0
        self._last = Features(0, 0.0, 0.0, 1.0, True)
        self.set_genre("pop")

    def set_genre(self, genre: str) -> None:
        """热切换混音模板：重建 6 个鼓件频段、门限、死区与切除频段。"""
        if self._rt is not None:
            self._rt.set_genre(genre)
            self.genre = self._rt.genre
            return
        if self._v2 is not None:
            self._v2.set_genre(genre)
            self.genre = self._v2.genre
            return
        prof = profile_for(genre)
        self.genre = prof.name
        b, t, d = prof.bands, prof.thr, prof.dead_ms
        self._kick = _Band(*b["kick"], LOW_N, t["kick"])
        self._tom = _Band(*b["tom"], LOW_N, t["tom"])
        self._body = _Band(*b["snare_body"], LOW_N, t["snare_body"])
        self._click = _Band(*b["kick_click"], HIGH_N, t["kick_click"])
        self._snap = _Band(*b["snare_snap"], HIGH_N, t["snare_snap"])
        self._hat = _Band(*b["hihat"], HIGH_N, t["hihat"])
        self._kick_peak, self._tom_peak = _Peak(d["kick"] / 1000), _Peak(d["tom"] / 1000)
        self._snare_peak = _Peak(d["snare_body"] / 1000)
        self._hat_peak = _Peak(d["hihat"] / 1000)
        self._cut_low = [_bins(lo, hi, LOW_N) for lo, hi in prof.cut]
        self._cut_high = [_bins(lo, hi, HIGH_N) for lo, hi in prof.cut]

    def bind_rt(self, feed) -> None:
        """DRUM_ENGINE=rt：把实时检测器的推送队列接到 16k 帧适配层。"""
        if self._rt is not None:
            self._rt.bind(feed)
        elif self._v2 is None:
            self._rt = OnsetEngine(SAMPLE_RATE)
            self._rt.bind(feed)

    def feed(self, frame: np.ndarray, now: float) -> Features:
        if self._rt is not None:
            return self._rt.feed(frame, now)
        if self._v2 is not None:
            return self._v2.feed(frame, now)
        # 消费一帧 PCM float32：两路 rfft + numpy，无 I/O
        self._seq += 1
        signal = np.asarray(frame, dtype=np.float32).ravel()
        if signal.size == 0:
            return self._last
        level = float(np.sqrt(np.mean(np.square(signal))))
        n = min(signal.size, LOW_WIN)
        mag = np.abs(np.fft.rfft(signal[-n:] * self._low_win[-n:], n=LOW_N))
        # 半帧重叠双短窗：起音落在帧首或帧尾都抓得到
        high = np.maximum(np.abs(np.fft.rfft(signal[:HIGH_N] * self._high_win, n=HIGH_N)),
                          np.abs(np.fft.rfft(signal[-HIGH_N:] * self._high_win, n=HIGH_N)))
        for lo, hi in self._cut_low:                # 先切干扰，再算瞬态
            mag[lo:hi] = 0.0
        for lo, hi in self._cut_high:
            high[lo:hi] = 0.0
        low_p, high_p = mag * mag, high * high
        v = {name: band.update(mag, low_p) for name, band in
             (("kick", self._kick), ("tom", self._tom), ("snare_body", self._body))}
        v |= {name: band.update(high, high_p) for name, band in
              (("kick_click", self._click), ("snare_snap", self._snap), ("hihat", self._hat))}
        self._flux += (ATTACK if self._kick.flux > self._flux else RELEASE) * (
            self._kick.flux - self._flux)
        low_g = self._kick.energy + self._tom.energy + self._body.energy + 1e-9
        high_g = self._click.energy + self._snap.energy + self._hat.energy + 1e-9
        kick = snare = tom = hat = 0.0
        if level >= SILENT_FLOOR:
            if self._kick.shared("kick", low_g) and self._click.shared("kick_click", high_g):
                kick = math.sqrt(v["kick"] * v["kick_click"])          # 低频 + 锤头
            if self._body.shared("snare_body", low_g) and self._snap.shared("snare_snap", high_g):
                snap_p = high_p[self._snap.sl]
                mean = float(snap_p.mean())
                flat = 0.0 if mean <= 1e-12 else float(
                    np.exp(np.log(snap_p + 1e-12).mean()) / mean)   # 几何/算术均值
                gate = min(1.0, max(0.0, (flat - FLAT[0]) / (FLAT[1] - FLAT[0])))
                body_gate = min(1.0, v["snare_body"] / BODY_MIN)       # 必须有鼓腔支撑
                snare = math.sqrt(v["snare_body"] * v["snare_snap"]) * gate * body_gate
            if self._tom.shared("tom", low_g):
                tom = v["tom"]
            if self._hat.shared("hihat", high_g):
                hat = v["hihat"]
        self._agc.append(level)
        reference = float(np.percentile(np.asarray(self._agc), 90)) if self._agc else 0.0
        tension = min(2.0, level / max(SILENT_FLOOR, reference))
        if level >= SILENT_FLOOR:
            self._last_loud = now
        self._last = Features(
            self._seq, level, self._flux, tension, (now - self._last_loud) >= PAUSE_SEC,
            self._snare_peak.fire(snare, now), self._kick_peak.fire(kick, now),
            self._hat_peak.fire(hat, now), self._tom_peak.fire(tom, now))
        if debug.ACTIVE:
            self._debug_publish(now, level, v, self._last)
        return self._last

    def _debug_publish(self, now: float, level: float, raw: dict[str, float],
                       feat: Features) -> None:
        """legacy 6 窄频段 → v2 的 12 谱带轴；未覆盖槽位留 0，地板恒 0（无校准）。"""
        kick, tom, body = raw["kick"], raw["tom"], raw["snare_body"]
        click, snap, hat = raw["kick_click"], raw["snare_snap"], raw["hihat"]
        flux = (kick, kick, tom, tom, tom, body, 0.0, 0.0, click, snap, hat, 0.0)
        debug.bus.publish(now, level, flux, (kick, tom, body, click, snap, hat),
                          (0.0,) * 12, (feat.kick, feat.snare, feat.tom, feat.hat),
                          {"kick": feat.kick, "snare": feat.snare,
                           "tom": feat.tom, "hat": feat.hat})

    def configure(self, low_band: tuple[float, float]) -> None:
        # 保留调用点：鼓件频段由混音模板决定
        self.low_band = low_band

    def snapshot(self) -> Features:
        return self._last
