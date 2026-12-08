"""app/daemon_supervisor.py — 确保 reachy daemon 在线（本地 USB 直连）。

流程：探测 `GET /api/daemon/status` → 不在线就拉起 `start-reachy-lite.fish <serial>`
（Lite 串口直连，`--no-media`）→ 轮询到就绪。只有本次拉起的 daemon 才会被关闭。
"""

from __future__ import annotations

import asyncio
import shutil
import signal
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "start-reachy-lite.fish"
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
    def __init__(self, host: str, port: int, serial: str = "auto") -> None:
        self.host = host
        self.port = port
        self.serial = serial
        self.proc: subprocess.Popen | None = None
        self.owned = False
        self.last_error = ""

    @property
    def base(self) -> str:
        return _base(self.host, self.port)

    def status(self) -> dict[str, Any] | None:
        return probe(self.host, self.port)

    async def ensure(self) -> dict[str, Any]:
        if (info := await asyncio.to_thread(self.status)) is not None:
            return info
        if self.proc is not None and self.proc.poll() is None:
            return await self._wait_ready()
        await asyncio.to_thread(self._spawn)
        return await self._wait_ready()

    def _spawn(self) -> None:
        if shutil.which("fish") is None or not SCRIPT.exists():
            raise DaemonError(f"缺少 fish 或 {SCRIPT.name}，无法自动拉起 daemon")
        cmd = ["fish", str(SCRIPT)]
        if self.serial and self.serial != "auto":
            cmd.append(self.serial)
        self.proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=subprocess.DEVNULL,
                                     stderr=subprocess.STDOUT, start_new_session=True)
        self.owned = True
        print(f"[DAEMON] 已拉起 {SCRIPT.name}（pid={self.proc.pid}，serial={self.serial}）", flush=True)

    async def _wait_ready(self) -> dict[str, Any]:
        deadline = time.monotonic() + READY_TIMEOUT
        while time.monotonic() < deadline:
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
        if self.proc is None or not self.owned:
            return
        try:
            with httpx.Client(timeout=3.0) as client:
                client.post(self.base + "/api/daemon/stop", params={"goto_sleep": "false"})
        except httpx.HTTPError:
            pass
        proc, self.proc = self.proc, None
        if proc.poll() is not None:
            return
        try:
            proc.send_signal(signal.SIGTERM)
            proc.wait(timeout=5)
        except (subprocess.TimeoutExpired, OSError):
            proc.kill()
        print("[DAEMON] 已停止本次拉起的 daemon", flush=True)
