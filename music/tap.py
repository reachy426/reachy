"""music/tap.py — Process Tap 抓音：编译 audio_tap 后读 16kHz PCM stdout。

失败/无权限 → 提示并返回 None，主程序自动降级 mic，绝不阻塞启动。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SWIFT = ROOT / "tools" / "audio_tap.swift"
BINARY = Path(os.path.expanduser("~/.reachy-mini/bin/audio_tap"))
FRAME_BYTES, BACKOFF_SEC = 480 * 4, 3.0

def ensure_binary() -> Path | None:
    """有现成二进制直接用；否则 swiftc 编译一次。失败返回 None。"""
    if BINARY.exists() and os.access(BINARY, os.X_OK):
        return BINARY
    swiftc = shutil.which("swiftc")
    if swiftc is None or not SWIFT.exists():
        print("[TAP] 缺少 swiftc 或 tools/audio_tap.swift，无法启用 Process Tap", flush=True)
        return None
    BINARY.parent.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.run([swiftc, "-O", str(SWIFT), "-o", str(BINARY)],
                              capture_output=True, text=True, timeout=180, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"[TAP] 编译失败：{type(exc).__name__}: {exc}", flush=True)
        return None
    if proc.returncode != 0:
        reason = (proc.stderr or "").strip().splitlines()
        print(f"[TAP] 编译失败：{reason[-1] if reason else proc.returncode}", flush=True)
        return None
    print(f"[TAP] 已编译：{BINARY}", flush=True)
    return BINARY
class StreamConverter:
    """原生格式 float32 交错 PCM → 16kHz 单声道 480 帧，喂给 AudioDsp。

    sink 非空时把「原采样率单声道」整块转交实时检测器：纯因果 DSP 在 48k 上跑，
    Core Audio 回调/读线程侧仍只有混缩与一次拷贝。
    """

    def __init__(self, dsp, rate: int = 48000, channels: int = 2,
                 target: int = 16000, frame: int = 480, sink=None) -> None:
        self.dsp = dsp
        self.step = max(1e-6, rate / target)
        self.channels = max(1, channels)
        self.frame = frame
        self.sink = sink
        self.pos = 0.0
        self._buf = np.zeros(0, dtype=np.float32)
        self._out = np.zeros(0, dtype=np.float32)

    def push(self, raw: bytes) -> None:
        data = np.frombuffer(raw, dtype="<f4")
        usable = data.size - data.size % self.channels
        if usable <= 0:
            return
        mono = data[:usable].reshape(-1, self.channels).mean(axis=1).astype(np.float32)
        if self.sink is not None:      # 原采样率直通实时检测器，不重采样
            self.sink(mono)
        self._buf = np.concatenate((self._buf, mono))
        out: list[float] = []
        while self.pos + 1 < self._buf.size:
            index = int(self.pos)
            frac = self.pos - index
            out.append(self._buf[index] * (1 - frac) + self._buf[index + 1] * frac)
            self.pos += self.step
        consumed = min(int(self.pos), max(0, self._buf.size - 1))
        self._buf = self._buf[consumed:]
        self.pos -= consumed
        if not out:
            return
        self._out = np.concatenate((self._out, np.asarray(out, dtype=np.float32)))
        while self._out.size >= self.frame:  # 只发整 480 样本帧
            chunk, self._out = self._out[:self.frame], self._out[self.frame:]
            self.dsp.feed(chunk, time.monotonic())

def kill_stale() -> int:
    """杀掉残留的 audio_tap：多实例抢同一个 Process Tap 会导致 rms=0.000。"""
    try:
        result = subprocess.run(["pkill", "-f", str(BINARY)], capture_output=True,
                                timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return 0
    time.sleep(0.2)   # 等内核回收 tap 句柄
    return 0 if result.returncode != 0 else 1

class TapCapture:
    def __init__(self, dsp, bundles: list[str] | None = None, sink=None) -> None:
        self.dsp = dsp
        self.bundles = bundles or []
        self.sink = sink
        self._stop = threading.Event()
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._format: tuple[int, int] = (48000, 2)
        self._ready = threading.Event()

    def start(self) -> bool:
        binary = ensure_binary()
        if binary is None:
            return False
        if kill_stale():
            print("[TAP] 已清理残留 audio_tap 进程", flush=True)
        self._thread = threading.Thread(target=self._run, args=(binary,),
                                       name="audio-tap", daemon=True)
        self._thread.start()
        return True

    def _run(self, binary: Path) -> None:
        failures = 0
        while not self._stop.is_set():
            try:
                self._proc = subprocess.Popen([str(binary), *self.bundles], stdout=subprocess.PIPE,
                                              stderr=subprocess.PIPE)
                self._ready.clear()
                threading.Thread(target=self._read_stderr, args=(self._proc.stderr,),
                                 name="audio-tap-log", daemon=True).start()
            except OSError as exc:
                print(f"[TAP] 启动失败：{type(exc).__name__}: {exc}", flush=True)
                return
            assert self._proc.stdout is not None
            self._pump(self._proc.stdout)
            code = self._proc.wait()
            if self._stop.is_set():
                return
            failures += 1
            if failures == 1:
                detail = ""
                if self._proc.stderr is not None:
                    detail = (self._proc.stderr.read() or b"").decode(errors="ignore").strip()[:120]
                print(f"[TAP] 流断开（exit {code}）{detail}，{BACKOFF_SEC:.0f}s 后重连", flush=True)
            self._stop.wait(BACKOFF_SEC)  # Spotify/Music 重启后自动重连

    def _read_stderr(self, stream) -> None:
        if stream is None:
            return
        for raw in iter(stream.readline, b""):
            line = raw.decode(errors="ignore").strip()
            if not line:
                continue
            if "format sr=" in line:
                parts = dict(p.split("=") for p in line.split() if "=" in p)
                try:
                    self._format = (int(parts.get("sr", 48000)), int(parts.get("ch", 2)))
                except ValueError:
                    self._format = (48000, 2)
                self._ready.set()
                continue
            print(line, flush=True)
        self._ready.set()

    def _pump(self, stdout) -> None:
        self._ready.wait(timeout=2.0)  # 等 Swift 报出原生采样率/声道
        rate, channels = self._format
        converter = StreamConverter(self.dsp, rate, channels, sink=self.sink)
        block = FRAME_BYTES * channels // 2
        while not self._stop.is_set():
            chunk = stdout.read(block)
            if not chunk:
                return
            converter.push(chunk)

    def stop(self) -> None:
        self._stop.set()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            proc.terminate()          # Swift 侧响应 SIGTERM 后正常退出
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()           # 兜底：强杀后再 wait，杜绝僵尸
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    pass
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None

def _rt_feed(dsp):
    """实时判定后端：按生效引擎起检测线程并绑定（rt / adtof）。

    走 dsp_factory.engine_name()：adtof 权重缺失时这里已回退 v2，不会误起 ONNX 线程。
    """
    from motion.dsp_factory import engine_name

    mode = engine_name()
    if mode == "adtof":
        from motion.adtof.capture import AdtofFeed

        feed = AdtofFeed(native_rate=48000)
        feed.stream.warmup()
        feed.start()
        dsp.bind(feed)
        print(f"[ONSET] ADTOF 滑窗已接入：W{feed.stream.window} "
              f"A{feed.stream.lookahead} S{feed.stream.step} "
              f"≈{feed.stream.latency_ms:.0f}ms → kick/snare/tom/hat"
              f"（{feed.stream.path.name}）", flush=True)
        return feed
    if mode != "rt" or not hasattr(dsp, "bind_rt"):
        return None
    from motion.rt_dsp import RtOnsetFeed

    feed = RtOnsetFeed()
    feed.start()
    dsp.bind_rt(feed)
    print(f"[ONSET] 实时检测器已接入：{feed.rate} Hz / hop "
          f"{feed.detector.cfg.hop}（因果 HPSS → kick/snare）", flush=True)
    return feed


def start_source(dsp, source: str, device: str = "") -> tuple[object | None, str]:
    """按 MUSIC_AUDIO_SOURCE 选择音源；失败返回 (None, 'mic')。"""
    mode = (source or "auto").strip().lower()
    if mode in ("auto", "tap"):
        feed = _rt_feed(dsp)
        capture = TapCapture(dsp, sink=feed.push if feed is not None else None)
        if capture.start():
            print("[GROOVE] 音源=Process Tap（16kHz 无损）", flush=True)
            return capture, "tap"
        if feed is not None:
            feed.stop()
        if mode == "tap":
            print("[GROOVE] Process Tap 不可用，降级 mic", flush=True)
            return None, "mic"
    if mode in ("auto", "blackhole") and device:
        from music.capture import start_capture

        capture = start_capture(device, dsp)
        if capture is not None:
            print(f"[GROOVE] 音源=BlackHole({device})", flush=True)
            return capture, "blackhole"
    print("[GROOVE] 音源=Reachy 麦克风", flush=True)
    return None, "mic"
