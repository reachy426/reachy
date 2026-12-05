"""DeepSeek and mlx_lm.server streaming transports."""
from __future__ import annotations

import json
from collections.abc import AsyncGenerator
from typing import cast

import httpx
from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam

from config import config

_PROMPT = [{"role": "user", "content": "你好"}]
_CLOUD_URL = "https://api.deepseek.com/chat/completions"
_cloud_http: httpx.AsyncClient | None = None


class CloudStreamError(RuntimeError):
    pass


def _cloud_session() -> httpx.AsyncClient:
    global _cloud_http
    if _cloud_http is None or _cloud_http.is_closed:
        _cloud_http = httpx.AsyncClient(http2=True, limits=httpx.Limits(keepalive_expiry=60.0),
                                         timeout=httpx.Timeout(10.0, read=None))
    return _cloud_http


async def close_cloud_session() -> None:
    if _cloud_http is not None:
        await _cloud_http.aclose()


class CloudClient:
    def __init__(self, key: str, model: str | None = None) -> None:
        self._headers = {"Authorization": f"Bearer {key}"}
        self.model = model or config.cloud_model

    def _body(self, messages: list[dict], *, stream: bool) -> dict:
        return {"model": self.model, "messages": messages, "max_tokens": 512 if stream else 1,
                "stream": stream, "temperature": config.cloud_temperature, "thinking": {"type": "disabled"}}

    async def probe(self) -> None:
        response = await _cloud_session().post(_CLOUD_URL, headers=self._headers,
                                               json=self._body(_PROMPT, stream=False))
        response.raise_for_status()
        if not response.json().get("choices"):
            raise CloudStreamError("probe returned no choices")

    async def stream(self, messages: list[dict]) -> AsyncGenerator[str, None]:
        async with _cloud_session().stream("POST", _CLOUD_URL, headers=self._headers,
                                           json=self._body(messages, stream=True)) as response:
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
                    choices = event.get("choices") or []
                    if choices:
                        text = (choices[0].get("delta") or {}).get("content")
                        if isinstance(text, str) and text:
                            yield text
                except (AttributeError, KeyError, TypeError, ValueError) as exc:
                    raise CloudStreamError("invalid DeepSeek SSE event") from exc
            raise CloudStreamError("DeepSeek closed stream without [DONE]")


class LocalClient:
    def __init__(self, base_url: str, model: str) -> None:
        self.model = model
        self.client = AsyncOpenAI(api_key="mlx", base_url=base_url, timeout=60.0)

    @staticmethod
    def extra() -> dict:
        return {"chat_template_kwargs": {"enable_thinking": False}, "repetition_penalty": 1.1}

    async def probe(self) -> None:
        await self.client.chat.completions.create(model=self.model, stream=False, max_tokens=1,
                                                  messages=[{"role": "user", "content": "你好"}],
                                                  extra_body=self.extra())

    async def stream(self, messages: list[dict]) -> AsyncGenerator[str, None]:
        response = await self.client.chat.completions.create(
            model=self.model, messages=cast("list[ChatCompletionMessageParam]", messages),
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
