"""app/session.py — 会话编排：连接后启动 voice/walle 循环，并暴露控制接口。

从 `main.py` 抽出（CLI 与 GUI 共用同一实现），行为与打印保持等价：
voice = Silero VAD → STT → LLM → Qwen3-TTS；walle = 拟声 + 50Hz 姿态。
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import numpy as np

from app.events import EventBus, TeeQueue
from brain import vision_tool
from brain.chat_api import make_chat
from brain.runtime import ReachyFSM, State
from brain.stt import STT
from brain.tts import make_tts
from brain.vad import VAD
from config import config, move_parts
from robot.audio import DuplexAudio
from robot.vision import FaceTracker

HOME_DURATION = 1.5


class RobotSession:
    """一个可启动/停止的互动会话；同一时刻只有一个。"""

    def __init__(self, mini, bus: EventBus | None = None, *,
                 factories: dict[str, Any] | None = None) -> None:
        self.mini = mini
        self.bus = bus
        self._factory: dict[str, Any] = {
            "duplex": DuplexAudio, "chat": make_chat, "stt": STT,
            "tts": make_tts, "vad": VAD, "vision": FaceTracker,
        }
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
        self.started_at = 0.0
        self._tasks: list[asyncio.Task] = []
        self._stop = asyncio.Event()
        self._watcher: asyncio.Task | None = None

    # ---- 生命周期 ----

    @property
    def active(self) -> bool:
        return bool(self._tasks) and not self._stop.is_set()

    def _emit(self, kind_: str, **data: Any) -> None:
        if self.bus is not None:
            self.bus.emit(kind_, **data)

    async def start(self, mode: str = "voice", fx: str = "eve_cute",
                    fx_params: str = "fx_params.json", *, stop_event: asyncio.Event | None = None,
                    duplex=None, vad_listen=None, vad_speak=None, stt=None, tts=None,
                    llm=None) -> None:
        if self.active:
            await self.stop()
        self._emit("stage", stage="session_start", mode=mode)
        self._stop = stop_event if stop_event is not None else asyncio.Event()
        self.mode = mode
        self.started_at = time.time()
        duplex = duplex if duplex is not None else self._factory["duplex"](gain=2.0)
        duplex.start()
        self.duplex = duplex
        fsm = ReachyFSM(self.mini)
        if self.bus is not None:
            fsm.transcripts = TeeQueue(self.bus)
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

    async def _start_walle(self, fsm: ReachyFSM, duplex: DuplexAudio) -> None:
        from brain.walle_mode import attach as attach_pet
        from brain.walle_mode import run_walle

        attach_pet(fsm, self.pet)
        self._tasks = [
            asyncio.create_task(fsm.motion_loop(self._stop, self.vision)),
            asyncio.create_task(run_walle(fsm, duplex, self._stop, self.vision, self.pet)),
        ]
        self._watcher = asyncio.create_task(self._supervise())
        self._emit("stage", stage="session_ready", mode="walle")

    async def _start_voice(self, fsm: ReachyFSM, duplex: DuplexAudio, *, vad_listen=None,
                           vad_speak=None, stt=None, tts=None, llm=None) -> None:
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

    # ---- 控制接口 ----

    async def play(self, kind: str, name: str, replace: bool = True) -> bool:
        fsm = self.fsm
        if fsm is None or self.mode is None:
            return False
        if kind in ("emotion", "dance"):
            from brain.music import music as music_mode

            if music_mode.enabled:
                self._emit("move", event="rejected", reason="听歌模式中")
                return False
            ok = fsm.moves.request("emotions" if kind == "emotion" else "dances", name,
                                   replace=replace)
            self._emit("move", event="request", kind=kind, name=name, ok=ok)
            return ok
        if kind == "walle":
            target = fsm.pet_engine or fsm.pet_audio
            ok = bool(target is not None and target.trigger(name))
            self._emit("move", event="request", kind=kind, name=name, ok=ok)
            return ok
        return False

    async def say(self, text: str) -> bool:
        if self.tts is None or self.duplex is None or not text.strip():
            return False
        try:
            async for pcm in self.tts.stream(text):
                await self.duplex.write(pcm)
            self.duplex.drain()
        except Exception as exc:  # noqa: BLE001 — 试听失败只回报错误
            self._emit("error", where="say", message=f"{type(exc).__name__}: {exc}")
            return False
        return True

    def set_fx(self, preset: str) -> bool:
        if self.fx is None:
            return False
        ok = self.fx.set_preset(preset)
        self._emit("voice", event="fx", preset=preset, ok=ok)
        return ok

    def fx_params(self) -> dict[str, float]:
        return self.fx.params() if self.fx is not None else {}

    def set_fx_params(self, params: dict[str, float]) -> bool:
        if self.fx is None:
            return False
        current = self.fx.params()
        merged = {**current, **{k: float(v) for k, v in params.items() if k in current}}
        self.fx._apply_params(merged)  # 参数面板直改同一份内部状态
        self.fx._export()
        return True

    def music(self, enabled: bool, preset: str | None = None) -> dict[str, Any]:
        from brain.music import music as music_mode
        from music.director import director

        if enabled:
            music_mode.enter()
        else:
            music_mode.exit_by_user("GUI 关闭")
        if preset:
            director.lock(preset)
        return {"enabled": music_mode.enabled, "preset": preset or "auto"}

    async def panic(self) -> None:
        await self.stop()
        from reachy_mini.reachy_mini import (
            INIT_ANTENNAS_JOINT_POSITIONS,
            INIT_HEAD_POSE,
        )

        await asyncio.to_thread(self.mini.goto_target, INIT_HEAD_POSE,
                                antennas=INIT_ANTENNAS_JOINT_POSITIONS, duration=HOME_DURATION)
        self._emit("stage", stage="homed")

    def snapshot(self) -> dict[str, Any]:
        fsm = self.fsm
        from brain.music import music as music_mode

        state = fsm.state.name if fsm is not None else "OFF"
        parts = sorted(move_parts())
        return {
            "mode": self.mode,
            "active": self.active,
            "state": state,
            "rms": round(float(getattr(fsm, "current_rms", 0.0) or 0.0), 4) if fsm else 0.0,
            "music": music_mode.enabled,
            "moveParts": parts,
            "fx": getattr(self.fx, "preset", None),
            "fxParams": self.fx_params(),
            "ttsReady": self.tts is not None,
            "llmEngine": getattr(self.llm, "engine", None),
            "vision": bool(self.vision is not None and self.vision.available),
            "error": self.last_error,
        }


def rms_of(chunk: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(chunk, dtype=np.float32)))) if chunk.size else 0.0


__all__ = ["RobotSession", "State", "rms_of"]
