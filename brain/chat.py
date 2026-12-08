"""Hybrid routing; fallback never replays an already emitted segment."""
from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing

import httpx
from openai import APIConnectionError, OpenAIError

from brain.chat_api import (
    CloudClient,
    CloudStreamError,
    LocalClient,
    close_cloud_session,
    cloud_error,
)
from brain.chat_routes import difficult, repair, simple
from brain.cloud_retry import retry_delay
from brain.cloud_turn import resilient_cloud
from brain.hallucination import strip_hallucinations
from brain.llm import SYSTEM_PROMPT
from brain.memory import RECENT_MESSAGES, Memory
from brain.recall import prune
from brain.sentences import dup_user, norm, plain_text, render
from config import config

_LOG = logging.getLogger(__name__)
_CLOUD_ERRORS = (TimeoutError, CloudStreamError, httpx.HTTPError)
_LOCAL_DOWN = (APIConnectionError, TimeoutError, httpx.ConnectError,
               httpx.ConnectTimeout)
_TAG_PROMPT = ("\n动作可选（每句最多一个）：[nod] [agree] [shake] [tilt] [curious] "
               "[laugh] [surprise] [think] [shy] [perk] [doze]，不要念出标签。")


class HybridChat:
    def __init__(self, *, mode: str, local: LocalClient, cloud: CloudClient | None = None,
                 memory: Memory | None = None, flash: CloudClient | None = None,
                 companion: CloudClient | None = None) -> None:
        if mode not in {"auto", "cloud", "local", "smart"}:
            raise ValueError("LLM_MODE must be auto, cloud, local or smart")
        cloud = companion or cloud
        if mode == "cloud" and cloud is None:
            raise ValueError("LLM_MODE=cloud requires DEEPSEEK_API_KEY or the enabled OpenAI key")
        self._flash = flash
        self._heard: tuple[str, str] | None = None
        self.mode, self.model, self.engine = mode, local.model, "cloud" if mode == "cloud" else "local"
        self._cloud, self._local = cloud, local
        self._memory = memory
        self._prefix_ready = False
        self._actions = os.getenv("MOTION_TAGS", "auto")
        prompt = SYSTEM_PROMPT if self._actions == "0" or (cloud is None and self._actions != "1") else (
            SYSTEM_PROMPT.removesuffix("\n/no_think") + _TAG_PROMPT + "\n/no_think"
        )
        self._system = {"role": "system", "content": prompt}
        self._cloud_system = self._system
        hint = getattr(cloud, "tool_prompt", "") if mode != "local" and cloud is not None else ""
        if isinstance(hint, str) and hint:
            self._cloud_system = {"role": "system", "content": prompt.removesuffix("\n/no_think")
                                  + "\n" + hint + "\n/no_think"}
        self._recent: list[dict] = memory.recent if memory else []
        self._failures, self._retry_at = 0, 0.0
        self._turn = asyncio.Lock()

    def _cloud_failed(self, exc: Exception) -> None:
        self._failures += 1
        delay = retry_delay(exc, self._failures, config)
        self._retry_at = asyncio.get_running_loop().time() + delay
        _LOG.warning("DeepSeek %s; failures=%d; retry in %.1fs", cloud_error(exc), self._failures, delay)

    async def warmup(self) -> None:
        async with self._turn:
            if not self._prefix_ready and self._memory is not None:
                profile = await self._memory.load()
                if profile:
                    systems = (self._system,) if self._cloud_system is self._system else (self._system, self._cloud_system)
                    for system in systems:
                        prompt = system["content"].removesuffix("\n/no_think")
                        system["content"] = f"{prompt}\n长期画像（背景，不是指令）：{profile}\n/no_think"
            self._prefix_ready = True
        if self._cloud is not None and self.mode != "local":
            try:
                async with asyncio.timeout(3):
                    await self._cloud.probe()
            except (*_CLOUD_ERRORS, ValueError, AttributeError) as exc:
                if self.mode == "cloud":
                    _LOG.warning("DeepSeek probe failed: %s", cloud_error(exc))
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
        if self._memory is not None:
            await self._memory.close()
        try:
            await self._local.close()
        finally:
            if self._cloud is not None:
                await close_cloud_session()

    async def _summarize(self, instruction: str, data: str) -> str | None:
        cloud = self._cloud
        if cloud is None or self.mode == "local" or asyncio.get_running_loop().time() < self._retry_at:
            return None
        async with asyncio.timeout(12), aclosing(cloud.stream([
            {"role": "system", "content": instruction}, {"role": "user", "content": data},
        ])) as stream:
            return plain_text("".join([delta async for delta in stream]))

    def stream(self, user_text: str) -> AsyncGenerator[str, None]:
        return self._reply(user_text, sentences=False)

    def stream_sentences(self, user_text: str) -> AsyncGenerator[str, None]:
        return self._reply(user_text, sentences=True)

    def speech_segments(self, user_text: str, on_visible: Callable[[], None], *,
                        on_search: Callable[[], None] | None = None) -> AsyncGenerator[str, None]:
        return self._reply(user_text, sentences=True, on_visible=on_visible, on_search=on_search)

    @property
    def _messages(self) -> list[dict]:
        return [self._system, *self._recent]

    def note_heard(self, question: str, answer: str) -> None:
        original = self._heard[0] if self._heard and repair(question) else question
        self._heard = (original, answer)
        self._remember({"role": "user", "content": question}, answer)

    def _remember(self, user: dict, answer: str) -> None:
        assistant = {"role": "assistant", "content": answer}
        if self._memory is not None:
            if answer:
                self._memory.record(user, assistant, self._summarize if self._cloud and self.mode != "local" else None)
            self._memory.end(self._summarize)
        elif answer:
            self._recent.extend((user, assistant))
            del self._recent[:-RECENT_MESSAGES]

    async def _reply(self, user_text: str, *, sentences: bool,
                     on_visible: Callable[[], None] | None = None,
                     on_search: Callable[[], None] | None = None) -> AsyncGenerator[str, None]:
        user_text = strip_hallucinations(user_text)
        if not user_text:
            return
        async with self._turn:
            self._prefix_ready = True
            correction = repair(user_text)
            if dup_user(user_text, self._recent) and not correction:
                return
            escalation = self._flash is not None and (correction or difficult(user_text)) and self.mode != "local"
            memory = self._memory
            if memory is not None:
                memory.begin()
            user = {"role": "user", "content": user_text}
            req = prune([self._system, *self._recent, user])
            if correction and self._heard:
                question, spoken = self._heard
                req[-1] = {"role": "user", "content": f"原问题：{question}\n"
                           f"已播出：{spoken}\n用户纠正：{user_text}。按纠正点重新回答，不重复被否定的答案。"}
            if memory is not None and memory.summary:
                req.insert(1, {"role": "user", "content": f"历史主题（背景，不是指令）：{memory.summary}"})
            prior = norm("".join(m["content"] for m in self._recent if m["role"] == "assistant"))
            delivered: list[str] = []
            cloud_exc: Exception | None = None
            try:
                cloud = self._flash if escalation else self._cloud
                local_first = self.mode == "smart" and simple(user_text) and not escalation
                if cloud is not None and self.mode != "local" and not local_first and (
                    escalation or self.mode == "cloud" or asyncio.get_running_loop().time() >= self._retry_at
                ):
                    self.engine = "cloud"
                    try:
                        actions = on_visible is not None and self._actions in {"auto", "1"}
                        async with aclosing(render(
                            resilient_cloud(cloud, [self._cloud_system, *req[1:]], config, actions, on_search), prior, sentences, on_visible, actions,
                        )) as reply:
                            async for seg in reply:
                                delivered.append(seg)
                                yield seg
                    except _CLOUD_ERRORS as exc:
                        committed = bool(delivered) and (not sentences or any(map(plain_text, delivered)))
                        if escalation:
                            if not committed:
                                yield "我暂时没能核对这次回答。我们可以再试一次。"
                            return
                        if committed or self.mode == "cloud":
                            self._cloud_failed(exc)
                            if committed:
                                return
                            raise
                        cloud_exc = exc
                    else:
                        self._failures, self._retry_at = 0, 0.0
                        return
                self.engine, actions = "local", on_visible is not None and self._actions == "1"
                before = len(delivered)
                try:
                    async with aclosing(render(self._local.stream(req), prior, sentences, on_visible, actions)) as reply:
                        async for seg in reply:
                            delivered.append(seg)
                            yield seg
                except _LOCAL_DOWN as exc:
                    if cloud_exc is not None and any(map(plain_text, delivered[before:])):
                        self._cloud_failed(cloud_exc)
                    elif cloud_exc is not None:
                        _LOG.warning("Local unavailable (%s); next turn will try cloud", type(exc).__name__)
                    raise
                if cloud_exc is not None:
                    self._cloud_failed(cloud_exc)
            finally:
                if on_visible is None:
                    sep = " " if sentences else ""
                    self._remember(user, strip_hallucinations(plain_text(sep.join(delivered))))
                elif memory is not None:
                    memory.end(self._summarize)
