"""brain/llm.py — 本地 MLX 流式对话（AsyncOpenAI 连 mlx_lm.server 的 OpenAI 兼容端点，无云 Key）。"""

from __future__ import annotations

import os
from collections.abc import AsyncGenerator
from contextlib import aclosing

from openai import OpenAIError

from brain.chat_api import LocalClient
from brain.hallucination import strip_hallucinations
from brain.sentences import SentenceBuffer, dup_user, is_echo, norm, plain_text
from config import config

MAX_HISTORY_MESSAGES = 16
SYSTEM_PROMPT = (
    "你是小瑞，一只桌面机器人。先回应用户原话的重点，直白具体，利用上下文，但不要复述上一句。"
    "禁用方言口癖，如「咋、啥、整、唠」。纯中文问就用纯中文答，纯英文问就用纯英文答；"
    "除非专有名词或用户先混说，不主动夹杂中英。"
    "闲聊用一到两句；深度话题用三到五句口语短句，说出观点并给具体例子。"
    "不用 Markdown、代码块、列表或第一第二第三。别说好问题、确实如此、你想聊聊什么呢，别机械反问。"
    "不知道就直说。没拿到日期或时间就别编造。别用客服套话或报系统错误。"
    "\n/no_think"
)


class MLXChat:
    """流式对话：AsyncOpenAI → mlx_lm.server OpenAI 兼容端点。滑动窗口上下文。"""

    def __init__(self, base_url: str | None = None, model: str | None = None) -> None:
        self.base_url = (base_url or os.environ.get("LLM_BASE_URL") or config.llm_base_url).rstrip("/")
        self.model = model or os.environ.get("LLM_MODEL") or config.llm_model
        self._messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
        self._local = LocalClient(self.base_url, self.model)
        self._client = self._local.client

    def _extra(self) -> dict:
        return self._local.extra()

    def _outbound(self) -> list[dict]:
        return [dict(m) for m in self._messages]

    def _prior_norm(self) -> str:
        return norm("".join(m["content"] for m in self._messages if m["role"] == "assistant"))

    async def warmup(self) -> None:
        try:
            await self._local.probe()
            print(f"[LLM] MLX 预热完成：{self.model}@{self.base_url}", flush=True)
        except OpenAIError as exc:
            print(f"[LLM] 预热失败（首次对话会再试）：{type(exc).__name__}: {exc}", flush=True)

    async def stream(self, user_text: str) -> AsyncGenerator[str, None]:
        user_text = strip_hallucinations(user_text)
        if not user_text or dup_user(user_text, self._messages):
            return
        prior = self._prior_norm()
        self._messages.append({"role": "user", "content": user_text})
        collected: list[str] = []
        try:
            async with aclosing(self._local.stream(self._outbound())) as chunks:
                async for delta in chunks:
                    collected.append(delta)
                    yield delta
        finally:
            cleaned = strip_hallucinations(plain_text("".join(collected)))
            if cleaned and not is_echo(cleaned, prior):
                self._messages.append({"role": "assistant", "content": cleaned})
            else:
                self._messages.pop()
            del self._messages[1:-MAX_HISTORY_MESSAGES]

    async def stream_sentences(self, user_text: str) -> AsyncGenerator[str, None]:
        cutter = SentenceBuffer(self._prior_norm())
        async with aclosing(self.stream(user_text)) as chunks:
            async for delta in chunks:
                for segment in cutter.feed(delta):
                    yield segment
        if tail := cutter.finish():
            yield tail
