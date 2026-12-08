"""Bridge lifecycle, session ownership, and 1 Hz telemetry."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable
from typing import Any

from app import fake as fakes
from app.actions import apply_pose
from app.daemon_supervisor import DaemonError, DaemonSupervisor
from app.events import EventBus
from app.finish_task import finish
from app.monitor import bridge_snapshot, telemetry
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
        self._transition = asyncio.Lock()
        self._stopping = 0
        self._session_launch = SessionLaunch(self._report_start_error)

    def _report_start_error(self, message: str) -> None:
        self.error = message
        self.bus.emit("error", where="session", message=message)

    def set_stage(self, stage: str, **data: Any) -> None:
        self.stage = stage
        self.bus.emit("stage", stage=stage, **data)

    async def connect(self) -> dict[str, Any]:
        async with self._transition:
            await finish(self._connect())
            return self.snapshot()

    async def _connect(self) -> None:
        if self.stage == "closed" or (self.fake and self.session is not None):
            return
        try:
            if self.mini is None:
                self.set_stage("daemon_probe", host=self.host, port=self.port)
            info = None if self.fake else await asyncio.to_thread(self.daemon.status)
            if self.mini is not None:
                client = getattr(self.mini, "client", None)
                if info is not None and client is not None and await asyncio.to_thread(client.is_connected):
                    return
                self.set_stage("daemon_probe", host=self.host, port=self.port)
                await self._disconnect(home=False)
            self.error = ""
            if self.fake:
                self.set_stage("daemon_ready", fake=True)
                self.mini = fakes.FakeMini()
            else:
                if info is None:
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
            if self._telemetry is None or self._telemetry.done():
                self._telemetry = asyncio.create_task(telemetry(self))
        except Exception as exc:  # noqa: BLE001 — 连接失败要如实回给界面
            self.error = str(exc) if isinstance(exc, DaemonError) else f"{type(exc).__name__}: {exc}"
            self.set_stage("error", message=self.error)
            self.bus.emit("error", where="connect", message=self.error)

    async def _disconnect(self, *, home: bool) -> None:
        try:
            await self._stop_session(home=home)
        finally:
            mini, self.mini, self.session = self.mini, None, None
            if (client := getattr(mini, "client", None)) is not None:
                await asyncio.to_thread(client.disconnect)

    def _connect_sdk(self):
        from robot.connection import ReachyConnection

        return ReachyConnection(host=self.host, port=self.port).connect()

    def _require_idle_transition(self) -> None:
        if self.stage in ("closing", "closed"):
            raise SessionStartError("后端正在退出", "session_closed", 409)
        if self._stopping or self._transition.locked():
            raise SessionStartError("设备正在连接、停止或移动，请稍后再试", "busy", 409)

    async def start_session(self, mode: str = "voice", fx: str = "eve_cute",
                            reload: tuple[str, ...] = ()) -> dict[str, Any]:
        self._require_idle_transition()
        async with self._transition:
            if self.session is None:
                await finish(self._connect())
            if self.session is None:
                raise SessionStartError(self.error or "未连接", "not_connected", 409)
            self._session_launch.start(self.session, mode, fx, reload)
            self.error = ""
            return {"mode": mode, "starting": True}

    def prepare_settings_restart(self, reload: tuple[str, ...]) -> Callable[[], None] | None:
        self._require_idle_transition()
        self._session_launch.require_idle()
        if (session := self.session) is None or not session.active:
            return None
        mode, fx = session.mode or "voice", session.snapshot()["fx"] or "none"
        # The settings writer calls this without yielding, once persistence has succeeded.
        return lambda: self._session_launch.start(session, mode, fx, reload, defer_preflight=True)

    async def set_pose(self, payload: dict[str, Any]) -> dict[str, float]:
        self._require_idle_transition()
        async with self._transition:
            if self.mini is None:
                raise SessionStartError("尚未连接真机", "not_connected", 409)
            if self._session_launch.pending or (self.session is not None and self.session.active):
                raise SessionStartError("会话运行中不允许手动姿态，请先停止互动", "busy", 409)
            return await finish(apply_pose(self.mini, payload))

    async def stop_session(self) -> dict[str, Any]:
        await finish(self._quiesce(close=False))
        return {"stopped": True}

    async def _stop_session(self, *, home: bool) -> None:
        await self._session_launch.cancel_pending()
        if self.session is not None:
            if home and self.mini is not None:
                await self.session.panic()
            else:
                await self.session.stop()

    async def shutdown(self) -> None:
        await finish(self._quiesce(close=True))

    async def _quiesce(self, *, close: bool) -> None:
        self._stopping += 1
        try:
            async with self._transition:
                if self.stage != "closed":
                    await (self._shutdown() if close else self._stop_session(home=True))
        finally:
            self._stopping -= 1

    async def _shutdown(self) -> None:
        self.set_stage("closing")
        if self._telemetry is not None:
            self._telemetry.cancel()
        try:
            if self.agents is not None:
                await self.agents.cancel()
        finally:
            try:
                await self._disconnect(home=True)
            finally:
                await asyncio.to_thread(self.daemon.shutdown)
                self.set_stage("closed")

    def snapshot(self) -> dict[str, Any]:
        return bridge_snapshot(self, VERSION)

    async def set_offline(self, enabled: bool) -> dict[str, Any]:
        async with self._transition:
            await finish(self._set_offline(enabled))
        return {"offline": self.offline}

    async def _set_offline(self, enabled: bool) -> None:
        if self.offline != enabled:
            self.offline = enabled
            os.environ["REACHY_OFFLINE"] = "1" if enabled else "0"
            self.bus.emit("state", offline=enabled)
            if enabled and self.agents is not None:
                await self.agents.cancel()
            session = self.session
            if session is not None and session.mode == "voice":
                await self._session_launch.cancel_pending()
                self._session_launch.start(session, "voice", session.snapshot()["fx"] or "none", ("llm",))
            elif session is not None and session.llm is not None:
                await session.llm.close()  # WALL·E can hold a warm but unused Voice client.
                session.llm = None
