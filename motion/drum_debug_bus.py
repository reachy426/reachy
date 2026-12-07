"""motion/drum_debug_bus.py — 零阻塞遥测总线：8s 环形缓冲 + 元数据时钟插值。

`DRUM_DEBUG_UI=1` 时主链路每帧 `publish`；关闭时 `ACTIVE=False`，调用点先判
`ACTIVE` 再拼参数，主链路只剩一次模块属性读取，不产生分配、不加锁、无 I/O。
落盘与推送全在 `motion/drum_debug_server.py` 的后台协程里。
"""
from __future__ import annotations

import os
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

ACTIVE = os.getenv("DRUM_DEBUG_UI", "").strip().lower() in ("1", "true", "yes", "on")
DRUMS = ("kick", "snare", "tom", "hat")
CAPACITY = 800          # 100Hz × 8s
EVENT_CAP = 256
DRIFT_MS = 600          # 元数据进度与插值偏差超过此值才重锚


@dataclass(frozen=True)
class Frame:
    """单帧快照：12 频段 + 4 类判定，全部为发布瞬间的只读元组。"""

    t: float
    rms: float
    flux: tuple[float, ...] = ()
    strength: tuple[float, ...] = ()
    floor: tuple[float, ...] = ()
    score: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    fired: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    best: str = ""
    diag: tuple[float, ...] = ()     # 引擎自定义诊断通道（rt = 门控因子/武装态）

    def as_dict(self, ts0: float) -> dict:
        return {"t": round(self.t - ts0, 3), "rms": round(self.rms, 4),
                "flux": [round(v, 4) for v in self.flux],
                "strength": [round(v, 3) for v in self.strength],
                "floor": [round(v, 3) for v in self.floor],
                "score": [round(v, 3) for v in self.score],
                "fired": [round(v, 3) for v in self.fired],
                "best": self.best,
                "diag": [round(v, 3) for v in self.diag]}


@dataclass
class Meta:
    """当前曲目 + 本地单调时钟锚点；`rate=0` 表示暂停（位置冻结）。"""

    name: str = ""
    artist: str = ""
    preset: str = ""
    mother: str = ""
    bpm: float = 0.0
    playing: bool = False
    duration_ms: int = 0
    anchor_ms: int = 0
    anchor: float = 0.0
    rate: float = 0.0
    key: str = ""

    def as_dict(self, position_ms: int) -> dict:
        return {"name": self.name, "artist": self.artist, "preset": self.preset,
                "mother": self.mother, "bpm": round(self.bpm, 1),
                "playing": self.playing, "duration_ms": self.duration_ms,
                "position_ms": position_ms}


@dataclass
class Telemetry:
    """线程安全侧写：只有主链路写缓冲、只有推送协程读，靠「最新帧 + 游标」解耦。"""

    frames: deque[Frame] = field(default_factory=lambda: deque(maxlen=CAPACITY))
    events: deque[dict] = field(default_factory=lambda: deque(maxlen=EVENT_CAP))
    meta: Meta = field(default_factory=Meta)
    _calibrator: Callable[[], float | None] | None = None
    _seq: int = 0

    # ---------- 写：主链路（10ms 一帧） ----------
    def publish(self, now: float, rms: float, flux: tuple[float, ...],
                strength: tuple[float, ...], floor: tuple[float, ...],
                score: tuple[float, ...], fired: dict[str, float], best: str = "",
                diag: tuple[float, ...] = (), record_events: bool = True) -> None:
        if not ACTIVE:
            return
        values: tuple[float, float, float, float] = (
            float(fired.get("kick", 0.0)), float(fired.get("snare", 0.0)),
            float(fired.get("tom", 0.0)), float(fired.get("hat", 0.0)))
        self.frames.append(Frame(now, rms, tuple(flux), tuple(strength), tuple(floor),
                                 (float(score[0]), float(score[1]), float(score[2]),
                                  float(score[3])), values, best, tuple(diag)))
        for name, value in zip(DRUMS, values) if record_events else ():
            if value > 0.0:
                self.events.append({"t": now, "drum": name, "velocity": round(value, 3)})
        self._seq += 1

    # ---------- 写：元数据（每 tick，重锚有去抖） ----------
    def publish_meta(self, playback=None, *, preset: str = "", mother: str = "",
                     bpm: float = 0.0, now: float | None = None) -> None:
        if not ACTIVE:
            return
        stamp = time.monotonic() if now is None else now
        name = getattr(playback, "name", "") or ""
        artist = getattr(playback, "artist", "") or ""
        key = f"{name}|{artist}"
        playing = bool(getattr(playback, "is_playing", False))
        progress = int(getattr(playback, "progress_ms", 0) or 0)
        self.meta.preset = preset or self.meta.preset
        self.meta.mother = mother or self.meta.mother
        self.meta.bpm = bpm or self.meta.bpm
        expected = self.position_ms(stamp)
        trusted = progress > 0          # AppleScript 源不带进度，不能拿 0 去重锚
        same = key == self.meta.key and playing == self.meta.playing
        if same and (not trusted or abs(progress - expected) <= DRIFT_MS):
            return
        if key != self.meta.key or (trusted and abs(progress - expected) > DRIFT_MS):
            base = progress
        else:
            base = expected            # 仅播放状态翻转：保留插值位置，冻结/继续都靠 rate
        self.meta.duration_ms = int(getattr(playback, "duration_ms", 0) or 0)
        self.meta.name, self.meta.artist, self.meta.key = name, artist, key
        self.meta.playing = playing
        self.meta.anchor_ms = max(0, int(base))
        self.meta.anchor = stamp
        self.meta.rate = 1.0 if playing else 0.0

    def calibrate(self, progress_ms: float, now: float | None = None) -> None:
        """用外部权威位置（AppleScript `player position`）重锚，消除轮询滞后。"""
        if not ACTIVE or self.meta.rate <= 0.0:
            return
        self.meta.anchor_ms = max(0, int(progress_ms))
        self.meta.anchor = time.monotonic() if now is None else now

    def set_calibrator(self, fn: Callable[[], float | None] | None) -> None:
        self._calibrator = fn

    def calibrate_now(self) -> None:
        """标注瞬间调用；无校准器或未在播放时静默跳过。"""
        if not ACTIVE or self._calibrator is None or not self.meta.playing:
            return
        try:
            value = self._calibrator()
        except Exception:  # noqa: BLE001 — 校准失败不影响标注落盘
            return
        if value is not None:
            self.calibrate(value)

    # ---------- 读：推送与标记 ----------
    def position_ms(self, now: float | None = None) -> int:
        stamp = time.monotonic() if now is None else now
        value = self.meta.anchor_ms + (stamp - self.meta.anchor) * 1000.0 * self.meta.rate
        value = max(0.0, value)
        if self.meta.duration_ms > 0:
            value = min(value, float(self.meta.duration_ms))
        return int(value)

    def clock(self, now: float | None = None) -> str:
        """`mm:ss.s`，供顶栏与标注落盘。"""
        centi = self.position_ms(now) // 100
        return f"{centi // 600:02d}:{centi // 10 % 60:02d}.{centi % 10}"

    def latest(self) -> Frame | None:
        return self.frames[-1] if self.frames else None

    def since(self, ts: float) -> list[Frame]:
        """ts 之后的帧（推送增量用；尾部向前扫到边界即停）。"""
        out = []
        for frame in reversed(self.frames):
            if frame.t <= ts:
                break
            out.append(frame)
        out.reverse()
        return out

    def window(self, ts: float, ms: float = 200.0) -> list[Frame]:
        """标注用 ±ms 特征窗（含边界）。"""
        lo, hi = ts - ms / 1000.0, ts + ms / 1000.0
        return [frame for frame in self.frames if lo <= frame.t <= hi]

    def reset(self) -> None:
        self.frames.clear()
        self.events.clear()
        self._seq = 0


bus = Telemetry()
