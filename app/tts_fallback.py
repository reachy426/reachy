"""Latch a cloud voice session to local TTS when a segment cannot start."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import aclosing
from typing import Any

import numpy as np

from app import settings_store
from brain.cloud_tts import CloudTTS
from brain.tts import LOCAL_TTS, TTSServiceError
from robot.audio import rms

FIRST_AUDIO_TIMEOUT = 5.0


class StickyTTS:
    def __init__(self, cloud: CloudTTS, load_local: Callable[[], Awaitable[Any]], notify: Callable[..., None]):
        self.engine = cloud.engine
        self._cloud, self._load_local, self._notify = cloud, load_local, notify
        self._local = None

    async def stream(self, text: str) -> AsyncGenerator[np.ndarray, None]:
        if not text.strip():
            return
        if self.engine != LOCAL_TTS:
            async with aclosing(self._cloud.stream(text)) as speech:
                try:
                    async with asyncio.timeout(FIRST_AUDIO_TIMEOUT):
                        first = await anext(speech)
                        while rms(first) <= 1e-4:
                            first = await anext(speech)
                except TimeoutError:
                    reason = "合成 5 秒内未出声"
                except StopAsyncIteration:
                    reason = "未返回可播放的声音"
                except TTSServiceError as exc:
                    reason = str(exc)
                else:
                    yield first
                    async for chunk in speech:
                        yield chunk
                    return  # A later failure must not replay a sentence already started.
            self._switch_to_local(reason)
        try:
            if self._local is None:
                self._local = await self._load_local()
        except Exception as exc:
            raise TTSServiceError("已切回本地 Qwen3-TTS，但无法启动本地语音；请检查本地模型权重和解释器") from exc
        async with aclosing(self._local.stream(text)) as speech:
            async for chunk in speech:
                yield chunk

    def _switch_to_local(self, reason: str) -> None:
        previous = self.engine
        self.engine = os.environ["TTS_BACKEND"] = LOCAL_TTS
        try:
            saved = settings_store.read_env().get("TTS_BACKEND", previous)
            if saved in ("", previous, LOCAL_TTS):
                settings_store.patch({"TTS_BACKEND": LOCAL_TTS})
                result = "已保存为默认引擎，手动重选云端并重启才再次联网"
            else:
                result = "保留了你刚保存的其他引擎设置，下次启动生效"
        except (OSError, ValueError):
            result = "未能保存，只在本次后端启动期间生效"
        message = f"{previous}：{reason}。已切回本地 Qwen3-TTS；{result}。"
        self._notify("tts", event="fallback", engine=self.engine, previous=previous, message=message)
        print(f"[TTS] {message}", flush=True)

    async def close(self) -> None:
        try:
            await self._cloud.close()
        finally:
            if self._local is not None:
                await self._local.close()
