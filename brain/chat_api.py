"""DeepSeek and mlx_lm.server streaming transports."""
from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import AsyncGenerator
from contextlib import aclosing
from importlib.util import find_spec
from typing import cast
from urllib.parse import urlsplit

import httpx
from openai import AsyncOpenAI, DefaultAsyncHttpxClient
from openai.types.chat import ChatCompletionMessageParam

from brain.music import MUSIC_PROMPT, SET_MUSIC
from brain.search import SEARCH_PROMPT, WEB_SEARCH, Search
from brain.vision_tool import SEE_CAMERA, VISION_PROMPT
from brain.vision_tool import available as vision_available
from config import config
from music.player_control import CONTROL_PROMPT, CONTROL_TOOLS, PLAY_PROMPT, PLAY_TRACK

_LOG = logging.getLogger(__name__)
_PROMPT = [{"role": "user", "content": "你好"}]
_CLOUD_URL = "https://api.deepseek.com/chat/completions"
_OPENAI_URL = "https://api.openai.com/v1/chat/completions"
_TOOL_MODELS = {"deepseek-chat", "deepseek-flash", "deepseek-v4-flash", "deepseek-v4-pro", "gpt-6.1-terra", "gpt-6-luna"}
_cloud_http: httpx.AsyncClient | None = None


class CloudStreamError(RuntimeError):
    pass


def _cloud_session() -> httpx.AsyncClient:
    global _cloud_http
    if _cloud_http is None or _cloud_http.is_closed:
        http2 = find_spec("h2") is not None
        if not http2:
            _LOG.warning("h2 unavailable; DeepSeek using HTTP/1.1")
        _cloud_http = httpx.AsyncClient(http2=http2, limits=httpx.Limits(keepalive_expiry=60.0),
                                         timeout=httpx.Timeout(10.0, read=None))
    return _cloud_http


async def close_cloud_session() -> None:
    if _cloud_http is not None:
        await _cloud_http.aclose()


def cloud_error(exc: Exception) -> str:
    if not isinstance(exc, httpx.HTTPStatusError):
        return type(exc).__name__
    response = exc.response
    detail = response.reason_phrase
    try:
        detail = str(response.json()["error"]["message"])
    except (ValueError, KeyError, TypeError, httpx.ResponseNotRead):
        pass
    for key in ("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "TAVILY_API_KEY", "BRAVE_API_KEY"):
        if secret := os.getenv(key):
            detail = detail.replace(secret, "[REDACTED]")
    detail = re.sub(r"(?i)\b(?:bearer\s+|sk-|tvly-)[a-z0-9_.-]+", "[REDACTED]", detail)
    return f"HTTP {response.status_code}: {' '.join(detail.split())[:160]}"


class CloudClient:
    def __init__(self, key: str, model: str | None = None, *, search: Search | None = None,
                 openai: bool = False) -> None:
        self._headers = {"Authorization": f"Bearer {key}"}
        self.model = model or config.cloud_model
        self.openai, self.url = openai, _OPENAI_URL if openai else _CLOUD_URL
        self.search = search if self.model in _TOOL_MODELS else None

    def tools(self) -> list[dict]:
        """本轮可用工具：搜索（有 Key）与按需单帧视觉（VLM 就绪）。"""
        if self.model not in _TOOL_MODELS:
            return []
        return ([WEB_SEARCH] if self.search is not None else []) + \
            ([SEE_CAMERA] if vision_available() else []) + \
            [SET_MUSIC, PLAY_TRACK, *CONTROL_TOOLS]

    @property
    def tool_prompt(self) -> str:
        hints = ((SEARCH_PROMPT, self.search is not None), (VISION_PROMPT, vision_available()),
                 (MUSIC_PROMPT, True), (PLAY_PROMPT, True), (CONTROL_PROMPT, True))
        return "\n".join(text for text, enabled in hints if enabled)

    def _body(self, messages: list[dict], *, stream: bool) -> dict:
        base = {"model": self.model, "messages": messages, "stream": stream}
        if self.openai:
            return {**base, "max_completion_tokens": 512 if stream else 8, "reasoning_effort": "none"}
        return {**base, "max_tokens": 512 if stream else 1, "temperature": config.cloud_temperature,
                "thinking": {"type": "disabled"}}

    async def probe(self) -> None:
        response = await _cloud_session().post(self.url, headers=self._headers,
                                               json=self._body(_PROMPT, stream=False))
        response.raise_for_status()
        if not response.json().get("choices"):
            raise CloudStreamError("probe returned no choices")

    async def stream(self, messages: list[dict]) -> AsyncGenerator[str, None]:
        async with aclosing(self.events(messages)) as events:
            async for delta in events:
                text = delta.get("content")
                if isinstance(text, str) and text:
                    yield text

    async def events(self, messages: list[dict], tools: list[dict] | None = None, *,
                     final: bool = False) -> AsyncGenerator[dict, None]:
        body = self._body(messages, stream=True)
        body["stream_options"] = {"include_usage": True}
        if tools:
            body["tools"] = tools
            if final:
                body["tool_choice"] = "none"
        async with _cloud_session().stream("POST", self.url, headers=self._headers, json=body) as response:
            if response.is_error:
                await response.aread()
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    return
                try:
                    event = json.loads(data)
                    if event.get("error"):
                        raise CloudStreamError("DeepSeek SSE error")
                    if usage := event.get("usage"):
                        print(f"[LLM_USAGE] {self.model} in={usage.get('prompt_tokens', 0)} "
                              f"out={usage.get('completion_tokens', 0)}", flush=True)
                    choices = event.get("choices") or []
                    if choices:
                        delta = choices[0].get("delta") or {}
                        if isinstance(delta, dict) and delta:
                            yield delta
                except (AttributeError, KeyError, TypeError, ValueError) as exc:
                    raise CloudStreamError("invalid DeepSeek SSE event") from exc
            raise CloudStreamError("DeepSeek closed stream without [DONE]")


class LocalClient:
    def __init__(self, base_url: str, model: str) -> None:
        self.base_url = base_url
        self.model = model
        self.client = AsyncOpenAI(api_key="mlx", base_url=base_url, timeout=60.0,
                                  http_client=DefaultAsyncHttpxClient(trust_env=False, follow_redirects=False))

    async def _model(self) -> str:
        """LOCAL_LLM_MODEL 留空时从 /v1/models 取第一个（兼容 mlx_vlm.server 纯文本）。"""
        if self.model:
            return self.model
        try:
            listing = await self.client.models.list()
            self.model = listing.data[0].id if listing.data else config.llm_model
        except Exception as exc:  # noqa: BLE001 — 探测失败回退默认模型
            print(f"[LOCAL] 模型探测失败({type(exc).__name__})，回退 {config.llm_model}", flush=True)
            self.model = config.llm_model
        print(f"[LOCAL] model={self.model} ← {self.base_url}/models", flush=True)
        return self.model

    @staticmethod
    def extra() -> dict:
        return {"chat_template_kwargs": {"enable_thinking": False}, "repetition_penalty": 1.1}

    async def probe(self) -> None:
        await self.client.chat.completions.create(model=await self._model(), stream=False, max_tokens=1,
                                                  messages=[{"role": "user", "content": "你好"}],
                                                  extra_body=self.extra())

    async def stream(self, messages: list[dict]) -> AsyncGenerator[str, None]:
        response = await self.client.chat.completions.create(
            model=await self._model(), messages=cast("list[ChatCompletionMessageParam]", messages),
            stream=True, temperature=config.local_temperature,
            presence_penalty=0.6, max_tokens=512, extra_body=self.extra(),
        )
        try:
            async for chunk in response:
                if chunk.choices and (text := chunk.choices[0].delta.content):
                    yield text
        finally:
            # SDK AsyncStream uses close; async-generator test doubles use aclose.
            close = getattr(response, "close", None) or getattr(response, "aclose", None)
            if close is not None:
                await close()

    async def close(self) -> None:
        await self.client.close()


def make_chat():
    from pathlib import Path

    from brain.chat import HybridChat
    from brain.memory import Memory

    offline = os.getenv("REACHY_OFFLINE") == "1"
    mode = "local" if offline else os.getenv("LLM_MODE", config.llm_mode).strip().lower()
    url = os.getenv("LOCAL_LLM_BASE_URL", os.getenv("LLM_BASE_URL", config.local_llm_base_url))
    model = os.getenv("LOCAL_LLM_MODEL", os.getenv("LLM_MODEL", config.local_llm_model))
    if offline and urlsplit(url).hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("离线对话只允许回环地址的本地 LLM")
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    search = os.getenv("WEB_SEARCH_ENABLED", str(config.web_search_enabled)).lower() in ("1", "true", "yes", "on")
    lookup = Search.from_env() if search and mode != "local" else None
    cloud = CloudClient(key, model=os.getenv("DEEPSEEK_MODEL", config.cloud_model),
                        search=lookup) if key and mode != "local" else None
    flash = CloudClient(key, "deepseek-flash", search=lookup) if cloud is not None else None
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    companion = CloudClient(openai_key, os.getenv("OPENAI_CHAT_MODEL", "gpt-6.1-terra"), search=lookup, openai=True) if (
        openai_key and mode != "local" and os.getenv("OPENAI_CHAT_ENABLED") == "1"
    ) else None
    if cloud is not None:
        print(f"[CLOUD] model={cloud.model} "
              f"tools={[tool['function']['name'] for tool in cloud.tools()]}", flush=True)
    return HybridChat(
        mode=mode, cloud=cloud, flash=flash, companion=companion, local=LocalClient(url, model),
        memory=Memory(Path.home() / ".reachy-mini" / "profile.json"),
    )
