"""brain/llm.py — 本地 Ollama 流式对话（AsyncOpenAI 连 OpenAI 兼容端点，无云 Key）。"""

from __future__ import annotations

import os
import re
from typing import AsyncIterator

from openai import AsyncOpenAI

DEFAULT_BASE_URL = "http://127.0.0.1:11434/v1"
DEFAULT_MODEL = "qwen3.5:2b"
_SENT_END = re.compile(r"[。！？!?.\n]")  # 句末标点，用于流式分句
NUM_CTX = 4096                  # 锁上下文窗口（经 options 透传；旧版 Ollama 需 Modelfile PARAMETER）
MAX_HISTORY_MESSAGES = 8        # 最近 4 轮（8 条 user/assistant）
SYSTEM_PROMPT = (
    "你是 Reachy，一只可爱的桌面机器人，精通中文、英文和日语。"
    "用户用什么语言提问，就用同一种语言自然、口语化地回复，不要拒绝说日语。"
    "仅允许使用中文、英文或日语回复；若遇到其他语种或疑似乱码，一律用中文礼貌追问。"
    "直接回答，共 1–3 句，首句务必简短自然；不要用 Markdown、代码块或列表。"
)


class OllamaChat:
    """流式对话：AsyncOpenAI → Ollama OpenAI 兼容端点。滑动窗口上下文。"""

    def __init__(self, base_url: str | None = None, model: str | None = None) -> None:
        self.base_url = (base_url or os.environ.get("LLM_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.model = model or os.environ.get("LLM_MODEL") or os.environ.get("OLLAMA_MODEL") or DEFAULT_MODEL
        self.keep_alive = os.environ.get("OLLAMA_KEEP_ALIVE", "30m")
        self._messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
        self._client = AsyncOpenAI(api_key="ollama", base_url=self.base_url, timeout=60.0)

    def _extra(self) -> dict:
        """Ollama 原生参数经 extra_body 透传：关思考 + keep_alive + num_ctx。

        OpenAI 兼容端点对 options/think/keep_alive 的支持随 Ollama 版本而异，
        未知字段会被安全忽略，因此 num_ctx 在旧版需靠 Modelfile PARAMETER 兜底。
        """
        return {
            "think": False,
            "keep_alive": self.keep_alive,
            "options": {"num_ctx": NUM_CTX},
        }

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
            print(f"[LLM] Ollama 预热完成：{self.model}@{self.base_url}", flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f"[LLM] 预热失败（首次对话会再试）：{type(exc).__name__}: {exc}", flush=True)

    async def stream(self, user_text: str) -> AsyncIterator[str]:
        """流式返回 assistant 增量文本。"""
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
            self._messages.append({"role": "assistant", "content": collected})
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
                seg = buf[:idx].strip()
                buf = buf[idx:]
                if len(seg) >= 3:
                    yield seg
        if buf.strip():
            yield buf.strip()
