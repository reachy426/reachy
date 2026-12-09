"""CLI 与 GUI 共用的会话编排；动作、试听和急停由 SessionControl 提供。"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from app.finish_task import finish
from app.live_settings import LiveConfigurationError, live_enabled, preflight_live
from app.media_settings import MIC_ENABLED, enabled
from app.session_control import SessionControl
from app.session_io import close_chat, close_session, halt, open_io, reset_io
from app.session_voice import start_voice
from brain.chat_api import make_chat
from brain.music import music
from brain.runtime import ReachyFSM, State
from brain.stt import STT
from brain.tts import make_tts, preflight_tts
from brain.vad import VAD
from config import config
from robot.audio import DuplexAudio
from robot.vision import FaceTracker


class RobotSession(SessionControl):
    """一个可启动/停止的互动会话；同一时刻只有一个。"""

    def __init__(self, mini, bus=None, *, factories=None) -> None:
        self.mini = mini
        self.bus = bus
        self._factory: dict[str, Any] = {"duplex": DuplexAudio, "chat": make_chat, "stt": STT,
                                         "tts": make_tts, "vad": VAD, "vision": FaceTracker}
        self._factory.update(factories or {})
        self.mode: str | None = None
        self.voice_backend = "local"
        self.voice_ready = self.muted = False
        self.fsm: ReachyFSM | None = None
        self.duplex: DuplexAudio | None = None
        self.tts = self.llm = self.stt = None
        self._preview: asyncio.Task | None = None
        self.vision: FaceTracker | None = None
        self.fx = None
        self.pet = None
        self.last_error = ""
        self._tasks: list[asyncio.Task] = []
        self._stop = asyncio.Event()
        self._watcher: asyncio.Task | None = None
        self._lifecycle = asyncio.Lock()

    @property
    def active(self) -> bool:
        return self._watcher is not None and not self._stop.is_set()

    def request_stop(self) -> None:
        self._stop.set()

    def set_muted(self, muted: bool) -> None:
        self.muted = muted
        if self.duplex is not None:
            self.duplex.muted = muted

    def set_mini(self, mini) -> None:
        self.mini = mini
        if self.fsm is not None:
            self.fsm.mini = mini
            self.fsm.hardware_attached_at = time.monotonic() if mini is not None else None
            self.fsm.head_limit.reset()

    def _emit(self, kind_: str, **data) -> None:
        if self.bus is not None:
            self.bus.emit(kind_, **data)

    def preflight(self, mode: str) -> None:
        if mode != "voice":
            return
        if live_enabled():
            if music.enabled:
                raise LiveConfigurationError("请先退出音乐模式，再启动千问 Live")
            if not enabled(MIC_ENABLED):
                raise LiveConfigurationError("麦克风已关闭，无法启动千问 Live")
            if not self._factory.get("allow_live", True):
                raise LiveConfigurationError("演示模式不连接付费千问 Live；请切回 local 或关闭演示模式")
            preflight_live()
        elif self._factory["tts"] is make_tts:
            preflight_tts()

    async def start(self, mode: str = "voice", fx: str = "eve_cute",
                    fx_params: str = "fx_params.json", *, stop_event=None, duplex=None,
                    vad_listen=None, vad_speak=None, stt=None, tts=None, llm=None,
                    reload: tuple[str, ...] = ()) -> None:
        async with self._lifecycle:
            if stop_event is not None and stop_event.is_set():
                return
            try:
                await self._open(mode, fx, fx_params, stop_event=stop_event, duplex=duplex,
                                 vad_listen=vad_listen, vad_speak=vad_speak,
                                 stt=stt, tts=tts, llm=llm, reload=reload)
            except asyncio.CancelledError:
                await finish(reset_io(self))
                raise

    async def _open(self, mode, fx, fx_params, *, stop_event, duplex, vad_listen, vad_speak, stt, tts, llm, reload):
        if self.active and self.mode == mode and not reload:
            if mode == "voice" and self.voice_backend == "local":
                self._set_voice_fx(fx, fx_params)
            return
        old_backend = self.voice_backend
        use_live = mode == "voice" and live_enabled()
        if use_live or (tts is None and (self.tts is None or reload)):
            self.preflight(mode)
        if any(key != "llm" for key in reload) or (use_live and self.voice_backend != "qwen_live" and self.tts is not None):
            await finish(close_session(self))
        elif self._tasks:
            await finish(halt(self))
        if "llm" in reload:
            await finish(close_chat(self))
        self._emit("stage", stage="session_start", mode=mode)
        self._stop = stop_event if stop_event is not None else asyncio.Event()
        self.mode = mode
        self.voice_backend = "qwen_live" if use_live else "local"
        self.voice_ready, self.last_error = False, ""
        if self.fsm is None:
            if duplex is None and not (mode == "music" and self._factory.get("no_duplex", False)):
                duplex = self._factory["duplex"](gain=1.0 if use_live else 2.0)
            await open_io(self, duplex)
        elif self.duplex is not None and (use_live or old_backend == "qwen_live"):
            self.duplex.gain = 1.0 if use_live else 2.0
        fsm, duplex = self.fsm, self.duplex
        assert fsm is not None
        if stop_event is not None and stop_event.is_set():
            return
        fsm.state, fsm.pet_engine, fsm.pet_audio, fsm._tts = State.IDLE, None, None, None
        if duplex is not None:
            duplex.drain()
            if mode != "voice" or use_live:
                duplex.fx = None
        if mode == "voice" and not use_live:
            self._set_voice_fx(fx, fx_params)
        elif mode == "walle":
            from brain.walle_mode import LOUD_RMS, attach, run_walle

            attach(fsm, self.pet)
            vad = self._factory["vad"](energy_threshold=max(0.02, LOUD_RMS * 0.6))
            self._tasks.append(asyncio.create_task(run_walle(fsm, duplex, self._stop, self.vision, self.pet, vad=vad)))
        self._tasks.append(asyncio.create_task(fsm.motion_loop(self._stop, self.vision)))
        if use_live:
            from app.session_live import start_live

            await start_live(self, fsm, duplex)
        elif mode == "voice" or (mode == "music" and duplex is not None):
            await start_voice(self, fsm, duplex, vad_listen=vad_listen, vad_speak=vad_speak,
                              stt=stt, tts=tts, llm=llm, partial=mode == "music")
        if config.drum_debug_ui and self._factory.get("media_metadata", True):
            from motion.drum_debug_server import serve

            self._tasks.append(serve())
        self._tasks.append(asyncio.create_task(self._stop.wait()))
        self._watcher = asyncio.create_task(self._supervise())
        self._emit("stage", stage="session_ready", mode=mode)

    async def wait(self) -> None:
        """阻塞到任一会话任务结束（供 CLI 复用）。"""
        if self._watcher is not None:
            await asyncio.shield(self._watcher)

    async def _supervise(self) -> None:
        tasks = [t for t in self._tasks]
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            if task.cancelled():
                continue
            exc = task.exception()
            if exc is not None:
                self.last_error = f"{type(exc).__name__}: {exc}"
                print(f"[SESSION] 循环异常退出：{self.last_error}", flush=True)
                self._emit("error", where="session", message=self.last_error)
        async with self._lifecycle:
            await close_session(self)

    async def reset_audio(self) -> None:
        async with self._lifecycle:
            await finish(reset_io(self))

    async def discard_chat(self) -> None:
        async with self._lifecycle:
            if self.mode in ("voice", "music") and self.voice_backend == "local":
                await finish(halt(self))
            await finish(close_chat(self))

    async def stop(self) -> None:
        await finish(self._stop_serialized())

    async def _stop_serialized(self) -> None:
        async with self._lifecycle:
            await close_session(self)


__all__ = ["RobotSession", "State"]
