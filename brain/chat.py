"""Hybrid routing; fallback never replays an already emitted segment."""
from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import AsyncGenerator
from contextlib import aclosing

import httpx
from openai import OpenAIError

from brain.chat_api import (
    CloudClient,
    CloudStreamError,
    LocalClient,
    close_cloud_session,
)
from brain.hallucination import strip_hallucinations
from brain.llm import SYSTEM_PROMPT
from brain.sentences import SentenceBuffer, dup_user, norm, plain_text
from config import config

_LOG = logging.getLogger(__name__)
_CLOUD_ERRORS = (TimeoutError, CloudStreamError, httpx.HTTPError)
_HISTORY_MESSAGES = 36


class HybridChat:
    def __init__(self, *, mode: str, local: LocalClient, cloud: CloudClient | None = None) -> None:
        if mode not in {"auto", "cloud", "local"}:
            raise ValueError("LLM_MODE must be auto, cloud or local")
        if mode == "cloud" and cloud is None:
            raise ValueError("LLM_MODE=cloud requires DEEPSEEK_API_KEY")
        self.mode = mode
        self.model = local.model
        self._cloud, self._local = cloud, local
        self._messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        self._failures = 0
        self._retry_at = 0.0
        self._turn = asyncio.Lock()

    def _cloud_failed(self, exc: Exception) -> None:
        self._failures += 1
        delay = config.cloud_retry_after
        if self._failures >= 3:
            delay = max(delay, config.cloud_recover_after)
        self._retry_at = asyncio.get_running_loop().time() + delay
        _LOG.warning("DeepSeek %s; failures=%d; retry in %.1fs", type(exc).__name__, self._failures, delay)

    async def warmup(self) -> None:
        if self._cloud is not None and self.mode != "local":
            try:
                async with asyncio.timeout(3):
                    await self._cloud.probe()
                _LOG.info("DeepSeek warmed up: %s", self._cloud.model)
            except (*_CLOUD_ERRORS, ValueError, AttributeError) as exc:
                if self.mode == "cloud":
                    raise
                self._cloud_failed(exc)
        elif self.mode == "auto":
            _LOG.warning("DEEPSEEK_API_KEY missing; using local chat")
        if self.mode != "cloud":
            try:
                async with asyncio.timeout(3):
                    await self._local.probe()
            except (OpenAIError, TimeoutError) as exc:
                _LOG.warning("Local warmup failed (%s); will retry on demand", type(exc).__name__)

    async def close(self) -> None:
        try:
            await self._local.close()
        finally:
            if self._cloud is not None:
                await close_cloud_session()

    async def _timed_cloud(self, cloud: CloudClient, messages: list[dict]) -> AsyncGenerator[str, None]:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + config.cloud_first_token_timeout
        visible = False
        prefix = ""
        async with aclosing(cloud.stream(messages)) as chunks:
            while True:
                try:
                    read_deadline = loop.time() + config.cloud_stall_timeout if visible else deadline
                    async with asyncio.timeout_at(read_deadline):
                        delta = await anext(chunks)
                except StopAsyncIteration:
                    if not visible:
                        raise CloudStreamError("DeepSeek returned no visible text") from None
                    return
                if not visible:
                    prefix += delta
                    visible = bool(plain_text(prefix))
                yield delta

    async def _render(self, chunks: AsyncGenerator[str, None], prior: str,
                      sentences: bool) -> AsyncGenerator[str, None]:
        cutter = SentenceBuffer(prior)
        async with aclosing(chunks):
            async for delta in chunks:
                if sentences:
                    for segment in cutter.feed(delta):
                        yield segment
                elif delta:
                    yield delta
        if sentences and (tail := cutter.finish()):
            yield tail

    async def stream(self, user_text: str) -> AsyncGenerator[str, None]:
        async with aclosing(self._reply(user_text, sentences=False)) as reply:
            async for delta in reply:
                yield delta

    async def stream_sentences(self, user_text: str) -> AsyncGenerator[str, None]:
        async with aclosing(self._reply(user_text, sentences=True)) as reply:
            async for segment in reply:
                yield segment

    async def _reply(self, user_text: str, *, sentences: bool) -> AsyncGenerator[str, None]:
        user_text = strip_hallucinations(user_text)
        if not user_text:
            return
        async with self._turn:
            if dup_user(user_text, self._messages):
                return
            user = {"role": "user", "content": user_text}
            req = [*self._messages, user]
            prior = norm("".join(m["content"] for m in self._messages if m["role"] == "assistant"))
            delivered: list[str] = []
            try:
                cloud = self._cloud
                if cloud is not None and self.mode != "local" and (
                    self.mode == "cloud" or asyncio.get_running_loop().time() >= self._retry_at
                ):
                    # After cooldown the next serialized turn is the only half-open attempt.
                    try:
                        async with aclosing(self._render(self._timed_cloud(cloud, req), prior, sentences)) as reply:
                            async for seg in reply:
                                delivered.append(seg)
                                yield seg
                    except _CLOUD_ERRORS as exc:
                        self._cloud_failed(exc)
                        if delivered:
                            return
                        if self.mode == "cloud":
                            raise
                    else:
                        self._failures, self._retry_at = 0, 0.0
                        return
                async with aclosing(self._render(self._local.stream(req), prior, sentences)) as reply:
                    async for seg in reply:
                        delivered.append(seg)
                        yield seg
            finally:
                sep = " " if sentences else ""
                text = strip_hallucinations(plain_text(sep.join(delivered)))
                if text:
                    self._messages.extend((user, {"role": "assistant", "content": text}))
                    del self._messages[1:-_HISTORY_MESSAGES]


def make_chat() -> HybridChat:
    mode = config.llm_mode
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    cloud = CloudClient(key) if key and mode != "local" else None
    if mode == "cloud" and cloud is None:
        raise ValueError("LLM_MODE=cloud requires DEEPSEEK_API_KEY")
    return HybridChat(mode=mode, cloud=cloud, local=LocalClient(config.llm_base_url, config.llm_model))
