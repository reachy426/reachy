"""app/fake.py — 无硬件替身：供 bridge 冒烟、CI 与界面联调。

只实现会话真正用到的接口（`set_target` / `goto_target` / 音频 / VAD / STT / TTS /
LLM / 相机），不模拟任何物理行为；`--fake-mini` 时由 bridge 注入。
"""

from __future__ import annotations

import asyncio
from math import pi, sin
from types import SimpleNamespace
from typing import Any

import numpy as np
from reachy_mini.utils import create_head_pose

from motion.player import MovePlayer


class FakeMini:
    def __init__(self) -> None:
        self.homes = 0
        self.motors = False

    def enable_motors(self) -> None:
        self.motors = True

    def set_target(self, head=None, antennas=None, body_yaw=0.0, **_: Any) -> None:
        pass

    def goto_target(self, head=None, antennas=None, body_yaw=0.0, duration: float = 1.0, **_) -> None:
        self.homes += 1

    def cancel_move(self) -> None:
        return None


class FakeMoves(MovePlayer):
    """Use a local demo gesture in place of downloaded recorded motion."""

    def _load(self, kind, name):
        duration = 1.2 if kind == "dances" else 0.7

        def evaluate(elapsed):
            wave = sin(2 * pi * elapsed / duration)
            return create_head_pose(pitch=4 * wave, degrees=True), [0.15 * wave, -0.15 * wave], 0.0

        return SimpleNamespace(duration=duration, timestamps=(duration,), evaluate=evaluate)


class FakeDuplex:
    """读永远返回静音帧；写只计数，避免占用真实设备。"""

    def __init__(self, gain: float = 1.0) -> None:
        from config import output_volume

        self.gain = gain
        self.output_volume = output_volume()
        self.fx = None
        self.played = 0
        self._stop = asyncio.Event()

    def start(self) -> None:
        return None

    def stop(self) -> None:
        self._stop.set()

    @property
    def is_playing(self) -> bool:
        return False

    async def read(self, timeout: float | None = None) -> np.ndarray | None:
        await asyncio.sleep(min(timeout or 0.5, 0.2))
        return np.zeros(480, dtype=np.float32)

    async def write(self, chunk: np.ndarray) -> None:
        self.played += int(chunk.size)

    async def write_marked(self, chunk: np.ndarray, on_first_pcm) -> None:
        await self.write(chunk)
        if on_first_pcm is not None:
            on_first_pcm()

    async def write_boundary(self, callback) -> None:
        callback()

    def drain(self) -> None:
        return None

    def clear_spk(self) -> None:
        return None


class FakeVAD:
    def __init__(self, energy_threshold: float = 0.0) -> None:
        self.threshold = energy_threshold

    def is_speech(self, frame: np.ndarray) -> bool:
        return False

    def reset(self) -> None:
        return None


class FakeSTT:
    last_emotion = None
    last_language_rejected = False

    async def transcribe(self, audio: np.ndarray, language: str | None = None) -> str:
        return ""


class FakeTTS:
    async def stream(self, text: str):
        yield np.zeros(1600, dtype=np.float32)

    async def close(self) -> None:
        return None


class FakeLLM:
    engine = "fake"

    def __init__(self) -> None:
        self.turns: list[str] = []

    async def warmup(self) -> None:
        return None

    def stream(self, messages):
        self.turns.append(str(messages))
        return iter(())

    async def close(self) -> None:
        return None


class FakeVision:
    available = False

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    def latest(self):
        return None

    def latest_kind(self):
        return ""

    def release(self) -> None:
        return None


def factories() -> dict[str, Any]:
    return {
        "duplex": FakeDuplex, "vad": FakeVAD, "stt": FakeSTT, "tts": FakeTTS,
        "chat": FakeLLM, "vision": FakeVision, "source": None, "allow_live": False,
        "moves": FakeMoves, "media_metadata": False,
    }
