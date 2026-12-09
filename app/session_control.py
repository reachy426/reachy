"""app/session_control.py — 会话控制面：动作/试听/声线/听歌/急停/快照。

由 `RobotSession` 继承；只读写会话自身的引用，不改变主循环与安全限幅。
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from config import move_parts, output_volume

HOME_DURATION = 1.5


async def home_mini(mini) -> None:
    from reachy_mini.reachy_mini import INIT_ANTENNAS_JOINT_POSITIONS, INIT_HEAD_POSE

    await asyncio.to_thread(mini.goto_target, INIT_HEAD_POSE,
                            antennas=INIT_ANTENNAS_JOINT_POSITIONS, duration=HOME_DURATION)


class SessionControl:
    """Mixin：属性与 `_emit` 由 `RobotSession` 提供（这里只声明供类型检查）。"""

    mini: Any
    bus: Any
    fsm: Any
    duplex: Any
    tts: Any
    llm: Any
    vision: Any
    fx: Any
    pet: Any
    mode: str | None
    voice_backend: str
    muted: bool
    last_error: str
    _preview: asyncio.Task | None
    _stop: asyncio.Event

    @property
    def active(self) -> bool:  # pragma: no cover - 由子类实现
        raise NotImplementedError

    async def stop(self) -> None:  # pragma: no cover - 由子类实现
        raise NotImplementedError

    def _emit(self, kind_: str, **data: Any) -> None:  # pragma: no cover - 由子类实现
        raise NotImplementedError


    async def play(self, kind: str, name: str, replace: bool = True) -> bool:
        fsm = self.fsm
        if not self.active or fsm is None:
            return False
        if kind in ("emotion", "dance"):
            if self.mini is None:
                return False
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
        if (not self.active or self.mode != "voice" or self.voice_backend != "local" or self.tts is None
                or self.duplex is None or self._preview is not None or not text.strip()):
            return False
        from brain.turn import speak_fixed

        self._preview = asyncio.current_task()
        try:
            return await speak_fixed(self.fsm, text, self.tts, self.duplex, self._stop)
        except Exception as exc:  # noqa: BLE001 — 试听失败只回报错误
            self._emit("error", where="say", message=f"{type(exc).__name__}: {exc}")
            return False
        finally:
            self._preview = None

    def submit_text(self, text: str) -> bool:
        if (not self.active or self.mode != "voice" or self.voice_backend != "local"
                or self.fsm is None or self.tts is None or self.duplex is None):
            return False
        return self.fsm.submit_text(text, self.duplex)

    async def _read_music(self, fsm, duplex) -> None:
        while not self._stop.is_set():
            frame = await duplex.read(timeout=0.5)
            if frame is not None and fsm.capture is None:
                fsm.dsp.feed(frame, time.monotonic())

    @staticmethod
    async def _load_tts(factory):
        task = asyncio.create_task(asyncio.to_thread(factory))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            def close_late(done):
                if not done.cancelled() and done.exception() is None:
                    asyncio.create_task(done.result().close())

            task.add_done_callback(close_late)
            raise

    def _set_voice_fx(self, preset: str, params_path: str) -> None:
        from voice_fx import RobotVoiceFX

        if preset == "none":
            self.duplex.fx = None
            return
        if self.fx is None:
            self.fx = RobotVoiceFX(preset, params_path=params_path)
        elif self.fx.preset != preset:
            self.fx.set_preset(preset)
        self.duplex.fx = self.fx

    def set_fx(self, preset: str) -> bool:
        if not self.active or self.mode != "voice" or self.voice_backend != "local" or self.fx is None:
            return False
        ok = self.fx.set_preset(preset)
        if ok:
            self.duplex.fx = self.fx
        self._emit("voice", event="fx", preset=preset, ok=ok)
        return ok

    def fx_params(self) -> dict[str, float]:
        return self.fx.params() if self.fx is not None else {}

    def set_fx_params(self, params: dict[str, float]) -> bool:
        if not self.active or self.mode != "voice" or self.voice_backend != "local" or self.fx is None:
            return False
        current = self.fx.params()
        merged = {**current, **{k: float(v) for k, v in params.items() if k in current}}
        self.fx._apply_params(merged)  # 参数面板直改同一份内部状态
        self.fx._export()
        return True

    def update_output_volume(self) -> None:
        if self.duplex is not None and hasattr(self.duplex, "output_volume"):
            self.duplex.output_volume = output_volume()

    def music(self, enabled: bool, preset: str | None = None) -> dict[str, Any]:
        from brain.music import music as music_mode
        from music.director import director

        if enabled:
            music_mode.enter(manual=True)   # GUI 有明确意图：暂停时也不自动撤回
        else:
            music_mode.exit_by_user("GUI 关闭")
        if preset:
            director.lock(preset)
        return {"enabled": music_mode.enabled, "preset": preset or "auto"}

    async def panic(self) -> None:
        await self.stop()
        if self.mini is not None:
            await home_mini(self.mini)
            self._emit("stage", stage="homed")

    def snapshot(self) -> dict[str, Any]:
        fsm = self.fsm
        from brain.music import music as music_mode

        state = fsm.state.name if fsm is not None else "OFF"
        parts = sorted(move_parts())
        is_live = self.mode == "voice" and self.voice_backend == "qwen_live"
        engine = "qwen_live" if is_live else getattr(self.llm, "engine", None)
        return {
            "mode": self.mode,
            "active": self.active,
            "state": state,
            "rms": round(float(getattr(fsm, "current_rms", 0.0) or 0.0), 4) if fsm else 0.0,
            "music": music_mode.enabled,
            "muted": self.muted,
            "moveParts": parts,
            "fx": getattr(getattr(self.duplex, "fx", None), "preset", None),
            "fxParams": self.fx_params() if self.mode == "voice" and not is_live else {},
            "ttsReady": self.mode == "voice" and self.active and not is_live and self.tts is not None,
            "ttsEngine": (getattr(self.tts, "engine", "local")
                          if self.mode == "voice" and not is_live and self.tts is not None else None),
            "llmEngine": engine if self.mode == "voice" else None,
            "vision": bool(self.vision is not None and self.vision.available),
            "error": self.last_error,
        }
