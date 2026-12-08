"""Bridge lifecycle, session ownership, and 1 Hz telemetry."""

from __future__ import annotations

import asyncio
import os
import time
from typing import Any

from app import fake as fakes
from app.actions import limits
from app.daemon_supervisor import DaemonError, DaemonSupervisor
from app.events import EventBus
from app.session import RobotSession
from app.session_launch import SessionLaunch, SessionStartError
from config import config

VERSION = "1.0.0"


class BridgeRuntime:
    def __init__(self, bus: EventBus, *, host: str | None = None, port: int | None = None,
                 serial: str = "auto", fake: bool = False, agents=None) -> None:
        self.bus, self.fake, self.agents = bus, fake, agents
        self.host = host or config.reachy_host
        self.port = port or config.reachy_port
        self.serial = serial
        self.daemon = DaemonSupervisor(self.host, self.port, serial)
        self.session: RobotSession | None = None
        self.mini = None
        self.stage = "init"
        self.error = ""
        self.offline = os.environ.get("REACHY_OFFLINE", "") == "1"
        self._telemetry: asyncio.Task | None = None
        self._connecting = asyncio.Lock()
        self._session_launch = SessionLaunch(self._report_start_error)

    def _report_start_error(self, message: str) -> None:
        self.error = message
        self.bus.emit("error", where="session", message=message)

    def set_stage(self, stage: str, **data: Any) -> None:
        self.stage = stage
        self.bus.emit("stage", stage=stage, **data)

    def _set_error(self, message: str, where: str = "connect") -> None:
        self.error = message
        self.set_stage("error", message=message)
        self.bus.emit("error", where=where, message=message)

    async def connect(self) -> dict[str, Any]:
        """确保 daemon 在线并连上真机；幂等，可重复调用。"""
        async with self._connecting:
            if self.session is not None or self.stage == "closed":
                return self.snapshot()
            self.error = ""
            try:
                if self.fake:
                    self.set_stage("daemon_probe")
                    self.set_stage("daemon_ready", fake=True)
                    self.mini = fakes.FakeMini()
                else:
                    self.set_stage("daemon_probe", host=self.host, port=self.port)
                    if await asyncio.to_thread(self.daemon.status) is None:
                        self.set_stage("daemon_start", serial=self.serial)
                    info = await self.daemon.ensure()
                    self.set_stage("daemon_ready", serial=info.get("serial") or self.serial)
                    self.set_stage("sdk_connect")
                    self.mini = await asyncio.to_thread(self._connect_sdk)
                self.set_stage("motors_enabled")
                self.set_stage("neutral_pose")
                factories = fakes.factories() if self.fake else {}
                if self.agents is not None:
                    factories["agent"] = self.agents.voice
                self.session = RobotSession(self.mini, self.bus, factories=factories)
                self.set_stage("connected", mode=None, fake=self.fake)
                self._start_telemetry()
            except DaemonError as exc:
                self._set_error(str(exc))
            except Exception as exc:  # noqa: BLE001 — 连接失败要如实回给界面
                self._set_error(f"{type(exc).__name__}: {exc}")
            return self.snapshot()

    def _connect_sdk(self):
        from robot.connection import ReachyConnection

        return ReachyConnection(host=self.host, port=self.port).connect()

    async def start_session(self, mode: str = "voice", fx: str = "eve_cute",
                            reload: tuple[str, ...] = ()) -> dict[str, Any]:
        if self.stage in ("closing", "closed"):
            raise SessionStartError("后端正在退出", "session_closed", 409)
        if self.session is None:
            await self.connect()
        if self.session is None:
            raise SessionStartError(self.error or "未连接", "not_connected", 409)
        self._session_launch.start(self.session, mode, fx, reload)
        self.error = ""
        return {"mode": mode, "starting": True}

    async def stop_session(self, *, home: bool = True) -> dict[str, Any]:
        if self.session is None:
            return {"stopped": True}
        await self._session_launch.cancel_pending()
        if home and self.mini is not None:
            await self.session.panic()
        else:
            await self.session.stop()
        return {"stopped": True}
    async def panic(self) -> dict[str, Any]:
        await self.stop_session()
        return {"ok": True}

    async def shutdown(self) -> None:
        async with self._connecting:
            if self.stage == "closed":
                return
            self.set_stage("closing")
            if self._telemetry is not None:
                self._telemetry.cancel()
            try:
                if self.agents is not None:
                    await self.agents.cancel()
                await self.stop_session()
            finally:
                await asyncio.to_thread(self.daemon.shutdown)
                self.set_stage("closed")

    def _start_telemetry(self) -> None:
        if self._telemetry is None or self._telemetry.done():
            self._telemetry = asyncio.create_task(self._telemetry_loop())

    async def _telemetry_loop(self) -> None:
        while True:
            try:
                if self.session is not None:
                    snap = self.session.snapshot()
                    snap.update({"t": time.time(), "stage": self.stage,
                                 "offline": self.offline, "rssMb": _rss_mb()})
                    self.bus.emit("telemetry", **snap)
                await asyncio.sleep(1.0)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 — 遥测失败不影响主链路
                self.bus.emit("error", where="telemetry", message=str(exc))
                await asyncio.sleep(2.0)

    def snapshot(self) -> dict[str, Any]:
        return {
            "version": VERSION,
            "stage": self.stage,
            "error": self.error,
            "fake": self.fake,
            "offline": self.offline,
            "serial": self.serial,
            "daemon": {"host": self.host, "port": self.port,
                       "reachable": bool(self.mini is not None)},
            "limits": limits(),
            "session": self.session.snapshot() if self.session is not None else None,
        }

    def devices(self) -> dict[str, Any]:
        rows: list[dict[str, Any]] = []
        if not self.fake:
            try:
                import sounddevice as sd

                rows = [{"index": i, "name": d["name"], "in": d["max_input_channels"],
                         "out": d["max_output_channels"]}
                        for i, d in enumerate(sd.query_devices())]
            except Exception as exc:  # noqa: BLE001 — 查设备失败只影响列表
                self.bus.emit("error", where="devices", message=str(exc))
        return {"audio": rows, "cameraKeywords": config.camera_keywords,
                "audioKeyword": config.audio_device_keyword,
                "serial": self.serial}

    async def set_offline(self, enabled: bool) -> dict[str, Any]:
        if self.offline != enabled:
            self.offline = enabled
            os.environ["REACHY_OFFLINE"] = "1" if enabled else "0"
            self.bus.emit("state", offline=enabled)
            if enabled and self.agents is not None:
                await self.agents.cancel()
            session = self.session
            if session is not None and session.mode == "voice":
                await self._session_launch.cancel_pending()
                await self.start_session("voice", session.snapshot()["fx"] or "none", ("llm",))
            elif session is not None and session.llm is not None:
                await session.llm.close()  # WALL·E can hold a warm but unused Voice client.
                session.llm = None
        return {"offline": self.offline}

def _rss_mb() -> int:
    try:
        import resource

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(peak / (1024 * 1024)) if peak > 1024 * 1024 else int(peak / 1024)
    except Exception:  # noqa: BLE001 — 取不到内存指标就不报
        return 0
