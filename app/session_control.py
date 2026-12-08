"""app/session_control.py — 会话控制面：动作/试听/声线/听歌/急停/快照。

由 `RobotSession` 继承；只读写会话自身的引用，不改变主循环与安全限幅。
"""

from __future__ import annotations

import asyncio
from typing import Any

from config import move_parts

HOME_DURATION = 1.5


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
    last_error: str

    @property
    def active(self) -> bool:  # pragma: no cover - 由子类实现
        raise NotImplementedError

    async def stop(self) -> None:  # pragma: no cover - 由子类实现
        raise NotImplementedError

    def _emit(self, kind_: str, **data: Any) -> None:  # pragma: no cover - 由子类实现
        raise NotImplementedError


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
