"""Bridge lifecycle, session ownership, and 1 Hz telemetry."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable
from typing import Any

from app import console_audio, session_hardware
from app import fake as fakes
from app.actions import apply_pose
from app.daemon_supervisor import DaemonSupervisor
from app.events import EventBus
from app.finish_task import finish
from app.live_settings import selected_voice_backend
from app.monitor import bridge_snapshot, telemetry
from app.session import RobotSession
from app.session_launch import SessionLaunch, SessionStartError
from config import config
from robot.audio import DuplexAudio
from robot.audio_devices import system_devices

VERSION = "1.0.0"


class BridgeRuntime:
    def __init__(self, bus: EventBus, *, host: str | None = None, port: int | None = None,
                 serial: str = "auto", fake: bool = False, agents=None, mac_audio: bool = False, labs=None) -> None:
        self.bus, self.fake, self.agents, self.labs = bus, fake, agents, labs
        self.host, self.port, self.serial = host or config.reachy_host, port or config.reachy_port, serial
        self.daemon = DaemonSupervisor(self.host, self.port, serial, stop_requested=self.startup_blocked)
        self.session: RobotSession | None = None
        self.mini = None
        self.stage, self.error, self.hardware_error = "init", "", ""
        self.mac_audio = mac_audio and not fake
        self.audio_available = not self.mac_audio
        autostart = self.mac_audio and selected_voice_backend() == "local"
        self.desired: tuple[str, str] | None = ("voice", "eve_cute") if autostart else None
        self.offline = os.environ.get("REACHY_OFFLINE", "") == "1"
        self._telemetry: asyncio.Task | None = None
        self._transition, self._hardware = asyncio.Lock(), asyncio.Lock()
        self.closing, self._stopping = False, 0
        self._motion_failed = False
        self._session_launch = SessionLaunch(self._report_start_error, self.startup_blocked)

    def get_session(self) -> RobotSession:
        if self.session is None:
            factories: dict[str, Any] = fakes.factories() if self.fake else {}
            if self.mac_audio:
                factories.update(duplex=lambda gain: DuplexAudio(system_devices(), gain=gain),
                                 no_duplex=not self.audio_available)
            if self.agents is not None:
                factories["agent"] = self.agents.voice
            factories["hardware_lost"] = self.motion_lost
            self.session = RobotSession(self.mini, self.bus, factories=factories)
            self._telemetry = asyncio.create_task(telemetry(self))
        return self.session

    def _report_start_error(self, message: str) -> None:
        self.error = message
        self.bus.emit("error", where="session", message=message)

    def set_stage(self, stage: str, **data: Any) -> None:
        if self.closing and stage not in ("closing", "closed"):
            return
        self.stage = stage
        self.bus.emit("stage", stage=stage, **data)

    def motion_lost(self, mini, exc: Exception) -> None:
        if mini is not None and mini is self.mini and not self._motion_failed:
            self._motion_failed = True
            if self.session is not None:
                self.session.set_mini(None)
            self.hardware_error = f"{type(exc).__name__}: {exc}"
            self.set_stage("hardware_error", detail=self.hardware_error)

    def startup_blocked(self) -> bool:
        return self.closing or self._stopping > 0

    async def connect(self) -> dict[str, Any]:
        if not self.startup_blocked():
            async with self._hardware:
                await finish(session_hardware.connect(self))
        return self.snapshot()

    def _connect_sdk(self):
        from robot.connection import ReachyConnection

        return ReachyConnection(host=self.host, port=self.port).connect(self.startup_blocked)

    def _require_startup(self, *, idle: bool = False) -> None:
        if self.startup_blocked():
            message, code = ("后端正在退出", "session_closed") if self.closing else ("会话正在停止，请稍后再试", "busy")
            raise SessionStartError(message, code, 409)
        if idle and self._transition.locked():
            raise SessionStartError("会话正在切换、停止或移动，请稍后再试", "busy", 409)

    async def start_session(self, mode: str = "voice", fx: str = "eve_cute",
                            reload: tuple[str, ...] = ()) -> dict[str, Any]:
        self._require_startup(idle=True)
        async with self._transition:
            if self.fake and self.session is None:
                await self.connect()
                self._require_startup()
            manual_voice = mode == "voice" and selected_voice_backend() != "local"
            if not self.audio_available and mode != "music":
                if manual_voice:
                    raise SessionStartError("麦克风或扬声器未就绪；设备可用后请手动启动 Live", "audio_unavailable", 409)
                self.desired = mode, fx
                return {"mode": mode, "starting": False}
            self._session_launch.start(self.get_session(), mode, fx, reload)
            if self.mac_audio and mode != "music":
                self.desired = None if manual_voice else (mode, fx)
            self.error = ""
            return {"mode": mode, "starting": True}

    async def update_audio(self, available: bool) -> dict[str, bool]:
        async with self._transition:
            self._require_startup()
            if not self.mac_audio:
                return {"available": self.audio_available}
            self.error = ""
            return await finish(console_audio.update(self, available))

    async def set_music(self, enabled: bool, preset: str | None) -> dict[str, Any]:
        self._require_startup(idle=True)
        async with self._transition:
            return await console_audio.set_music(self, enabled, preset)

    def prepare_settings_restart(self, reload: tuple[str, ...]) -> Callable[[], None] | None:
        self._require_startup(idle=True)
        self._session_launch.require_idle()
        if (session := self.session) is None or not session.active:
            return None
        if session.mode == "voice" and session.voice_backend == "qwen_live":
            return None  # Changes to local engines must not reopen a paid connection.
        mode, fx = session.mode or "voice", session.snapshot()["fx"] or "none"
        return lambda: self._session_launch.start(session, mode, fx, reload, defer_preflight=True)

    async def set_pose(self, payload: dict[str, Any]) -> dict[str, float]:
        self._require_startup(idle=True)
        async with self._transition, self._hardware:
            self._require_startup()
            if self.mini is None or self._motion_failed:
                raise SessionStartError("尚未连接真机", "not_connected", 409)
            if self._session_launch.pending or (self.session is not None and self.session.active):
                raise SessionStartError("会话运行中不允许手动姿态，请先停止互动", "busy", 409)
            return await finish(apply_pose(self.mini, payload))

    async def stop_session(self) -> dict[str, Any]:
        self.desired, self._stopping = None, self._stopping + 1
        console_audio.request_stop(self)
        try:
            await finish(self._panic())
        finally:
            self._stopping -= 1
        return {"stopped": True}

    async def _panic(self) -> None:
        async with self._transition:
            try:
                await self._stop_session()
            finally:
                async with self._hardware:
                    await session_hardware.home(self)

    async def _stop_session(self) -> None:
        await self._session_launch.cancel_pending()
        if self.session is not None:
            await self.session.stop()

    async def shutdown(self) -> None:
        if not self.closing:
            self.closing = self.daemon.closing = True
            self.desired = None
            self.set_stage("closing")
            console_audio.request_stop(self)
        await finish(self._shutdown())

    async def _shutdown(self) -> None:
        async with self._transition:
            if self.stage != "closed":
                try:
                    await console_audio.shutdown_sessions(self)
                finally:
                    if self._telemetry is not None:
                        self._telemetry.cancel()
                        await asyncio.gather(self._telemetry, return_exceptions=True)
                    async with self._hardware:
                        await session_hardware.close(self)

    def snapshot(self) -> dict[str, Any]:
        return bridge_snapshot(self, VERSION)

    async def set_offline(self, enabled: bool) -> dict[str, Any]:
        async with self._transition:
            self._require_startup()
            await finish(console_audio.set_offline(self, enabled))
        return {"offline": self.offline}
