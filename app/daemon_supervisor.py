"""app/daemon_supervisor.py — 确保 reachy daemon 在线（本地 USB 直连）。

先复用在线 daemon；本地默认端口不可用时用当前解释器启动 Lite (--no-media)。
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
READY_TIMEOUT = 30.0


class DaemonError(RuntimeError):
    """daemon 无法启动或不可达。"""


def _base(host: str, port: int) -> str:
    return f"http://{host}:{port}"


def probe(host: str, port: int, timeout: float = 2.0) -> dict[str, Any] | None:
    """返回 daemon status JSON；不可达返回 None（不抛异常）。"""
    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.get(_base(host, port) + "/api/daemon/status")
        if response.status_code != 200:
            return None
        body = response.json()
        return body if isinstance(body, dict) else {"ready": bool(body)}
    except (httpx.HTTPError, ValueError):
        return None


class DaemonSupervisor:
    def __init__(self, host: str, port: int, serial: str = "auto", *,
                 stop_requested: Callable[[], bool] = lambda: False) -> None:
        self.host = host
        self.port = port
        self.serial = serial
        self.proc: subprocess.Popen | None = None
        self.last_error = ""
        self.closing = False
        self._stop_requested = stop_requested

    @property
    def base(self) -> str:
        return _base(self.host, self.port)

    def status(self) -> dict[str, Any] | None:
        return probe(self.host, self.port)

    async def ensure(self) -> dict[str, Any]:
        info = await asyncio.to_thread(self.status)
        if self.closing or self._stop_requested():
            raise DaemonError("已停止连接")
        if info is not None:
            return info
        if self.proc is None or self.proc.poll() is not None:
            await asyncio.to_thread(self._spawn)
        return await self._wait_ready()

    def _spawn(self) -> None:
        if self.closing or self._stop_requested():
            return
        if self.host not in ("127.0.0.1", "localhost") or self.port != 8000:
            raise DaemonError(f"daemon 无法连接（{self.base}）；仅自动启动本地 8000 上的 Lite")
        env = os.environ.copy()
        env.setdefault("GST_REGISTRY", f"/tmp/reachy-lite-gst-registry-{os.getuid()}.bin")
        env.setdefault("GST_REGISTRY_FORK", "no")
        # SDK import sets GStreamer paths; remove the incompatible Python plugin before daemon main().
        entry = '''
import os
from reachy_mini.daemon.app.main import main
for key in ("GST_PLUGIN_PATH_1_0", "GST_PLUGIN_SYSTEM_PATH_1_0"):
    os.environ[key] = os.pathsep.join(p for p in os.environ.get(key, "").split(os.pathsep)
                                     if p and "/gstreamer_python/" not in p)
main()
'''
        self.proc = subprocess.Popen([sys.executable, "-c", entry, "--no-media",
                                      "--no-wake-up-on-start", "--no-goto-sleep-on-stop",
                                      "--serialport", self.serial or "auto"], cwd=ROOT, env=env)
        print(f"[DAEMON] 已拉起本地 Lite（pid={self.proc.pid}）", flush=True)

    async def _wait_ready(self) -> dict[str, Any]:
        deadline = time.monotonic() + READY_TIMEOUT
        while time.monotonic() < deadline:
            if self.closing or self._stop_requested():
                raise DaemonError("已停止连接")
            info = await asyncio.to_thread(self.status)
            if info is not None:
                return info
            if self.proc is not None and self.proc.poll() is not None:
                self.last_error = f"daemon 进程退出码 {self.proc.returncode}"
                raise DaemonError(self.last_error)
            await asyncio.sleep(0.5)
        self.last_error = f"{READY_TIMEOUT:.0f}s 内 daemon 未就绪（{self.base}）"
        raise DaemonError(self.last_error)

    def shutdown(self) -> None:
        """只关闭自己拉起的 daemon，避免打断用户已运行的实例。"""
        proc, self.proc = self.proc, None
        if proc is None or proc.poll() is not None:
            return
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        print("[DAEMON] 已停止本次拉起的 daemon", flush=True)
