"""CLI 与 GUI 共用的会话编排；动作、试听和急停由 SessionControl 提供。"""

from __future__ import annotations

import asyncio
from typing import Any

from app.session_control import SessionControl
from app.session_io import close_io, open_io
from brain.chat_api import make_chat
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

    @property
    def active(self) -> bool:
        return bool(self._tasks) and not self._stop.is_set()

    def _emit(self, kind_: str, **data) -> None:
        if self.bus is not None:
            self.bus.emit(kind_, **data)

    def preflight(self, mode: str) -> None:
        if mode == "voice" and self._factory["tts"] is make_tts:
            preflight_tts()

    async def start(self, mode: str = "voice", fx: str = "eve_cute",
                    fx_params: str = "fx_params.json", *, stop_event=None, duplex=None,
                    vad_listen=None, vad_speak=None, stt=None, tts=None, llm=None,
                    reload: tuple[str, ...] = ()) -> None:
        if self.active and self.mode == mode and not reload:
            if mode == "voice":
                self._set_voice_fx(fx, fx_params)
            return
        if tts is None and (self.tts is None or reload):
            self.preflight(mode)
        if self.mode == "music" and mode != "music":
            self.music(False)
        if any(key != "llm" for key in reload):
            await self.stop()
        elif self.active:
            await self._halt()
        if "llm" in reload and self.llm is not None:
            await self.llm.close()
            self.llm = None
        self._emit("stage", stage="session_start", mode=mode)
        self._stop = stop_event if stop_event is not None else asyncio.Event()
        self.mode = mode
        if self.duplex is None:
            open_io(self, duplex if duplex is not None else self._factory["duplex"](gain=2.0))
        fsm, duplex = self.fsm, self.duplex
        assert fsm is not None and duplex is not None
        fsm.state, fsm.pet_engine, fsm.pet_audio, fsm._tts = State.IDLE, None, None, None
        duplex.drain()
        if mode == "voice":
            self._set_voice_fx(fx, fx_params)
            await self._start_voice(fsm, duplex, vad_listen=vad_listen, vad_speak=vad_speak,
                                    stt=stt, tts=tts, llm=llm)
        elif mode == "walle":
            from brain.walle_mode import LOUD_RMS, attach, run_walle

            duplex.fx = None
            attach(fsm, self.pet)
            vad = self._factory["vad"](energy_threshold=max(0.02, LOUD_RMS * 0.6))
            self._tasks = [asyncio.create_task(run_walle(fsm, duplex, self._stop, self.vision, self.pet, vad=vad))]
        else:
            duplex.fx = None
            self._tasks = [asyncio.create_task(self._read_music(fsm, duplex))]
        self._tasks.append(asyncio.create_task(fsm.motion_loop(self._stop, self.vision)))
        if config.drum_debug_ui:
            from motion.drum_debug_server import serve

            self._tasks.append(serve())
        self._tasks.append(asyncio.create_task(self._stop.wait()))
        self._watcher = asyncio.create_task(self._supervise())
        self._emit("stage", stage="session_ready", mode=mode)

    async def _start_voice(self, fsm, duplex, *, vad_listen=None, vad_speak=None,
                           stt=None, tts=None, llm=None) -> None:
        fsm.pet_audio = self.pet
        vad_listen = vad_listen or self._factory["vad"](energy_threshold=0.013)
        vad_speak = vad_speak or self._factory["vad"](energy_threshold=0.048)
        fsm.vads = (vad_listen, vad_speak)
        self.stt, self.tts = stt or self.stt, tts or self.tts
        if self.stt is None:
            self._emit("stage", stage="stt_load")
            self.stt = await asyncio.to_thread(self._factory["stt"])
        if self.tts is None:
            self._emit("stage", stage="tts_load")
            self.tts = await self._load_tts(self._factory["tts"])
        if self.llm is None:
            self.llm = llm if llm is not None else self._factory["chat"]()
            await self.llm.warmup()
        self._tasks = [
            asyncio.create_task(fsm.listen_loop(duplex, vad_listen, vad_speak, self.stt, self._stop)),
            asyncio.create_task(fsm.respond_loop(duplex, self.llm, self.tts, self._stop)),
        ]

    async def wait(self) -> None:
        """阻塞到任一会话任务结束（供 CLI 复用）。"""
        if self._watcher is not None:
            await asyncio.gather(self._watcher, return_exceptions=True)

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
        await self.stop()

    async def _halt(self) -> None:
        if self._watcher is not None and self._watcher is not asyncio.current_task():
            self._watcher.cancel()
            await asyncio.gather(self._watcher, return_exceptions=True)
        self._watcher = None
        self._stop.set()
        fsm, duplex = self.fsm, self.duplex
        if fsm is not None and duplex is not None:
            try:
                fsm.interrupt_turn(duplex)
            except Exception as exc:  # noqa: BLE001 — 停止链路尽力而为
                print(f"[SESSION] 中断清理失败：{type(exc).__name__}: {exc}", flush=True)
        tasks = self._tasks + ([self._preview] if self._preview is not None else [])
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks = []
        if fsm is not None:
            while not fsm.transcripts.empty():
                fsm.transcripts.get_nowait()

    async def stop(self) -> None:
        await self._halt()
        try:
            await close_io(self)
        finally:
            tts, fx, llm = self.tts, self.fx, self.llm
            self.tts = self.llm = self.fx = self.stt = None
            self.fsm = self.duplex = None
            if self.mode is not None:
                self.music(False)
            self.mode = None
            try:
                if tts is not None and hasattr(tts, "close"):
                    await tts.close()
            finally:
                if fx is not None:
                    fx.close()
                if llm is not None and hasattr(llm, "close"):
                    await llm.close()
            self._emit("stage", stage="session_stopped")


__all__ = ["RobotSession", "State"]
