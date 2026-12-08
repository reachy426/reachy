"""CLI 与 GUI 共用的会话编排；动作、试听和急停由 SessionControl 提供。"""

from __future__ import annotations

import asyncio
from typing import Any

from app.events import TeeQueue
from app.session_control import SessionControl
from brain import vision_tool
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
        self.tts = None
        self.llm = None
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
                    vad_listen=None, vad_speak=None, stt=None, tts=None, llm=None) -> None:
        if tts is None:
            self.preflight(mode)
        if self.active:
            await self.stop()
        self._emit("stage", stage="session_start", mode=mode)
        self._stop = stop_event if stop_event is not None else asyncio.Event()
        self.mode = mode
        duplex = duplex if duplex is not None else self._factory["duplex"](gain=2.0)
        duplex.start()
        self.duplex = duplex
        fsm = ReachyFSM(self.mini)
        if self.bus is not None:
            fsm.transcripts = TeeQueue(self.bus)
            fsm.dialogue = self._emit
        self.fsm = fsm
        if mode == "voice" and fx != "none":
            from voice_fx import RobotVoiceFX

            self.fx = duplex.fx = RobotVoiceFX(fx, params_path=fx_params)
            print(f"[FX] 声线预设 {self.fx.preset}（{fx_params} 可热更新）", flush=True)
        from walle_pet import WallePetEngine

        self.pet = WallePetEngine()
        vision_factory = self._factory["vision"]
        self.vision = (vision_factory(config.camera_keywords, config.camera_index,
                                      fps=config.vision_fps,
                                      lost_seconds=config.vision_lost_seconds)
                       if config.vision_enabled else None)
        vision_tool.attach(self.vision)
        source = self._factory.get("source")
        if source is None:
            from music.tap import start_source as source

        fsm.capture, audio_mode = source(fsm.dsp, config.music_audio_source,
                                         config.music_audio_device)
        if audio_mode != "mic":
            from motion.audio_dsp import BLACKHOLE_BAND

            fsm.dsp.configure(BLACKHOLE_BAND)
        fsm._duplex = duplex
        if mode == "walle":
            await self._start_walle(fsm, duplex)
        else:
            await self._start_voice(fsm, duplex, vad_listen=vad_listen, vad_speak=vad_speak,
                                    stt=stt, tts=tts, llm=llm)
        if config.drum_debug_ui:
            from motion.drum_debug_server import serve

            self._tasks.append(serve())
        self._tasks.append(asyncio.create_task(self._stop.wait()))

    async def _start_walle(self, fsm, duplex) -> None:
        from brain.walle_mode import attach as attach_pet
        from brain.walle_mode import run_walle

        attach_pet(fsm, self.pet)
        self._tasks = [
            asyncio.create_task(fsm.motion_loop(self._stop, self.vision)),
            asyncio.create_task(run_walle(fsm, duplex, self._stop, self.vision, self.pet)),
        ]
        self._watcher = asyncio.create_task(self._supervise())
        self._emit("stage", stage="session_ready", mode="walle")

    async def _start_voice(self, fsm, duplex, *, vad_listen=None, vad_speak=None,
                           stt=None, tts=None, llm=None) -> None:
        fsm.pet_audio = self.pet
        vad_listen = vad_listen or self._factory["vad"](energy_threshold=0.013)
        vad_speak = vad_speak or self._factory["vad"](energy_threshold=0.048)
        fsm.vads = (vad_listen, vad_speak)
        if stt is None:
            self._emit("stage", stage="stt_load")
            stt = await asyncio.to_thread(self._factory["stt"])
        if tts is None:
            self._emit("stage", stage="tts_load")
            self.tts = await asyncio.to_thread(self._factory["tts"])
        else:
            self.tts = tts
        self.llm = llm if llm is not None else self._factory["chat"]()
        await self.llm.warmup()
        self._tasks = [
            asyncio.create_task(fsm.motion_loop(self._stop, self.vision)),
            asyncio.create_task(fsm.listen_loop(duplex, vad_listen, vad_speak, stt, self._stop)),
            asyncio.create_task(fsm.respond_loop(duplex, self.llm, self.tts, self._stop)),
        ]
        self._watcher = asyncio.create_task(self._supervise())
        self._emit("stage", stage="session_ready", mode="voice")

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

    async def stop(self) -> None:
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
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []
        if self.vision is not None:
            self.vision.release()
            self.vision = None
        capture = getattr(fsm, "capture", None) if fsm is not None else None
        if capture is not None and hasattr(capture, "stop"):
            capture.stop()
        if duplex is not None:
            duplex.stop()
        tts, fx, llm = self.tts, self.fx, self.llm
        self.tts = self.llm = self.fx = None
        try:
            if tts is not None and hasattr(tts, "close"):
                await tts.close()
        finally:
            if fx is not None:
                fx.close()
            if llm is not None and hasattr(llm, "close"):
                await llm.close()
        self.fsm = self.duplex = None
        self.mode = None
        self._emit("stage", stage="session_stopped")
__all__ = ["RobotSession", "State"]
