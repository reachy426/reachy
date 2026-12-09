"""Process Tap: stream 16 kHz PCM from the bundled or cached Swift helper."""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

from music.tap_pcm import StreamConverter

ROOT = Path(__file__).resolve().parents[1]
SWIFT = ROOT / "tools" / "audio_tap.swift"
BINARY = Path(os.path.expanduser("~/.reachy-mini/bin/audio_tap"))
FRAME_BYTES, BACKOFF_SEC = 480 * 4, 3.0

def ensure_binary() -> Path | None:
    if bundled := os.environ.get("REACHY_CONSOLE_AUDIO_TAP"):
        if os.access(bundled, os.X_OK):
            return Path(bundled)
        print("[TAP] App 内的抓音组件不可执行，请重新安装控制台", flush=True)
        return None
    if BINARY.exists() and os.access(BINARY, os.X_OK) and (
        not SWIFT.exists() or BINARY.stat().st_mtime >= SWIFT.stat().st_mtime
    ):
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


class TapCapture:
    def __init__(self, dsp, bundles: list[str] | None = None, feed=None,
                 *, stop_requested: Callable[[], bool] = lambda: False) -> None:
        self.dsp = dsp
        self.bundles = bundles or []
        self.feed = feed
        self._stop_requested = stop_requested
        self._spawn_lock = threading.Lock()
        self._stop = threading.Event()
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._format: tuple[int, int] = (48000, 2)
        self._ready = threading.Event()

    def start(self, binary: Path | None = None) -> bool:
        binary = binary or ensure_binary()
        if binary is None:
            print("[TAP] state=unavailable", flush=True)
            return False
        self._thread = threading.Thread(target=self._run, args=(binary,),
                                       name="audio-tap", daemon=True)
        self._thread.start()
        return True

    def _run(self, binary: Path) -> None:
        while not self._stop.is_set():
            try:
                with self._spawn_lock:
                    if self._stop.is_set() or self._stop_requested():
                        return
                    self._ready.clear()
                    proc = self._proc = subprocess.Popen([str(binary), *self.bundles], stdout=subprocess.PIPE,
                                                         stderr=subprocess.PIPE)
                threading.Thread(target=self._read_stderr, args=(proc.stderr,),
                                 name="audio-tap-log", daemon=True).start()
            except OSError:
                print("[TAP] state=unavailable", flush=True)
                return
            assert proc.stdout is not None
            self._pump(proc.stdout)
            proc.wait()
            if not self._stop.is_set():
                print("[TAP] state=unavailable", flush=True)
                self._stop.wait(BACKOFF_SEC)  # Reconnect after the player restarts.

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
        converter = StreamConverter(self.dsp, rate, channels, sink=self.feed.push if self.feed else None)
        block = FRAME_BYTES * channels // 2
        while not self._stop.is_set():
            chunk = stdout.read(block)
            if not chunk:
                return
            if status := converter.push(chunk):
                print(f"[TAP] state={status}", flush=True)

    def stop(self) -> None:
        with self._spawn_lock:
            self._stop.set()
            proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()      # Swift 侧响应 SIGTERM 后正常退出
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except (ProcessLookupError, subprocess.TimeoutExpired):
                    pass
            except ProcessLookupError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
        if self.feed is not None:
            self.feed.stop()
            self.feed = None

def _rt_feed(dsp):
    from motion.dsp_factory import engine_name

    mode = engine_name()
    if mode == "adtof":
        from motion.adtof.capture import AdtofFeed

        feed = AdtofFeed(native_rate=48000)
        feed.stream.warmup()
        dsp.bind(feed)
        feed.start()
        return feed
    if mode != "rt" or not hasattr(dsp, "bind_rt"):
        return None
    from motion.rt_dsp import RtOnsetFeed

    feed = RtOnsetFeed()
    dsp.bind_rt(feed)
    feed.start()
    return feed


def prepare_source(source: str) -> Path | None:
    return ensure_binary() if (source or "").strip().lower() in ("", "auto", "tap") else None


def start_source(dsp, source: str, device: str = "") -> tuple[object | None, str]:
    return start_prepared_source(dsp, source, device, binary=prepare_source(source))


def start_prepared_source(dsp, source: str, device: str, *, binary: Path | None,
                          stop_requested: Callable[[], bool] = lambda: False) -> tuple[object | None, str]:
    mode = (source or "auto").strip().lower()
    if stop_requested():
        return None, "mic"
    if binary is not None:
        capture = TapCapture(dsp, feed=_rt_feed(dsp), stop_requested=stop_requested)
        try:
            capture.start(binary)
        except BaseException:
            capture.stop()
            raise
        print("[GROOVE] 音源=Process Tap（等待有效 PCM）", flush=True)
        return capture, "tap"
    if mode == "tap":
        print("[GROOVE] Process Tap 不可用，降级 mic", flush=True)
    if mode in ("auto", "blackhole") and device:
        from music.capture import start_capture

        capture = start_capture(device, dsp)
        if capture is not None:
            print(f"[GROOVE] 音源=BlackHole({device})", flush=True)
            return capture, "blackhole"
    print("[GROOVE] 备用音源=会话麦克风", flush=True)
    return None, "mic"
