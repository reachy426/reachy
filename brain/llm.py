"""brain/llm.py — 本地 MLX 流式对话（AsyncOpenAI 连 mlx_lm.server 的 OpenAI 兼容端点，无云 Key）。"""

from __future__ import annotations

import os
import re
from typing import AsyncIterator

from openai import AsyncOpenAI

from brain.hallucination import strip_hallucinations

DEFAULT_BASE_URL = "http://127.0.0.1:8080/v1"
DEFAULT_MODEL = "mlx-community/Qwen3.5-2B-4bit"
_SENT_END = re.compile(r"[。！？!?.\n]")  # 句末标点，用于流式分句
MAX_HISTORY_MESSAGES = 8        # 最近 4 轮（8 条 user/assistant）
SYSTEM_PROMPT = (
    "你是 Reachy，一只可爱的桌面机器人，精通中文、英文和日语。"
    "用户用什么语言提问，就用同一种语言自然、口语化地回复，不要拒绝说日语。"
    "仅允许使用中文、英文或日语回复；若遇到其他语种或疑似乱码，一律用中文礼貌追问。"
    "直接回答，共 1–3 句，首句务必简短自然；不要用 Markdown、代码块或列表。"
    "\n/no_think"
)


class MLXChat:
    """流式对话：AsyncOpenAI → mlx_lm.server OpenAI 兼容端点。滑动窗口上下文。"""

    def __init__(self, base_url: str | None = None, model: str | None = None) -> None:
        self.base_url = (base_url or os.environ.get("LLM_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.model = model or os.environ.get("LLM_MODEL") or DEFAULT_MODEL
        self._messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
        self._client = AsyncOpenAI(api_key="mlx", base_url=self.base_url, timeout=60.0)

    def _extra(self) -> dict:
        """MLX 参数经 extra_body 透传：关闭思考模式。"""
        return {"chat_template_kwargs": {"enable_thinking": False}}

    async def warmup(self) -> None:
        """启动预热：发一条 1-token 请求把模型拉入内存。失败不致命，仅告警。"""
        try:
            await self._client.chat.completions.create(
                model=self.model,
                messages=[{"role": "user", "content": "你好"}],
                stream=False,
                max_tokens=1,
                extra_body=self._extra(),
            )
            print(f"[LLM] MLX 预热完成：{self.model}@{self.base_url}", flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f"[LLM] 预热失败（首次对话会再试）：{type(exc).__name__}: {exc}", flush=True)

    async def stream(self, user_text: str) -> AsyncIterator[str]:
        """流式返回 assistant 增量文本。字幕幻觉不入历史。"""
        user_text = strip_hallucinations(user_text)
        if not user_text:
            return
        self._messages.append({"role": "user", "content": user_text})
        collected = ""
        try:
            resp = await self._client.chat.completions.create(
                model=self.model,
                messages=self._messages,
                stream=True,
                temperature=0.7,
                max_tokens=256,
                extra_body=self._extra(),
            )
            async for chunk in resp:
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                if delta is None or not delta.content:
                    continue
                collected += delta.content
                yield delta.content
        finally:
            cleaned = strip_hallucinations(collected)
            if cleaned:
                self._messages.append({"role": "assistant", "content": cleaned})
            elif self._messages and self._messages[-1].get("role") == "user":
                self._messages.pop()
            if len(self._messages) > MAX_HISTORY_MESSAGES + 1:
                self._messages = [self._messages[0]] + self._messages[-MAX_HISTORY_MESSAGES:]

    async def stream_sentences(self, user_text: str) -> AsyncIterator[str]:
        """流式返回完整句子（≥3 字且以 。！？!?. 或换行结尾）。"""
        buf = ""
        async for delta in self.stream(user_text):
            buf += delta
            while True:
                m = _SENT_END.search(buf)
                if not m:
                    break
                idx = m.end()
                seg = strip_hallucinations(buf[:idx].strip())
                buf = buf[idx:]
                if len(seg) >= 3:
                    yield seg
        tail = strip_hallucinations(buf.strip())
        if tail:
            yield tail
