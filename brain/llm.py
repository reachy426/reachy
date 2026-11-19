"""brain/llm.py — DeepSeek 流式对话（openai.AsyncOpenAI，复用连接池）。"""

from __future__ import annotations

import os
import re
from typing import AsyncIterator

from openai import AsyncOpenAI

DEFAULT_BASE_URL = "https://api.deepseek.com"
_SENT_END = re.compile(r"[。！？!?.\n]")  # 句末标点，用于流式分句
MODEL = "deepseek-chat"  # 锁定 deepseek-chat（禁用 reasoner）
MAX_HISTORY_MESSAGES = 12  # 最近 6 轮对话（12 条 user/assistant）
SYSTEM_PROMPT = (
    "你是 Reachy，一只可爱的桌面机器人，精通中文、英文和日语。"
    "用户用什么语言提问，就用同一种语言自然、口语化地回复，不要拒绝说日语。"
    "仅允许使用中文、英文或日语回复；若遇到其他语种或疑似乱码，一律用中文礼貌追问。"
    "首句务必简短自然（一句即可），随后再展开补充；不要用 Markdown、代码块或列表。"
)


class DeepSeekChat:
    """流式 SSE 对话，滑动窗口上下文。支持 DeepSeek 与本地 OpenAI 兼容服务（LM Studio/Ollama）。"""

    def __init__(self, api_key: str | None = None, base_url: str | None = None) -> None:
        self.api_key = api_key or os.environ.get("DEEPSEEK_API_KEY")
        if not self.api_key:
            raise RuntimeError("未设置 DEEPSEEK_API_KEY 环境变量，无法调用 LLM")
        self.base_url = (base_url or os.environ.get("LLM_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self._messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
        self._client = AsyncOpenAI(api_key=self.api_key, base_url=self.base_url, timeout=60.0)

    async def stream(self, user_text: str) -> AsyncIterator[str]:
        """流式返回 assistant 增量文本。"""
        self._messages.append({"role": "user", "content": user_text})
        collected = ""
        try:
            resp = await self._client.chat.completions.create(
                model=MODEL,
                messages=self._messages,
                stream=True,
                temperature=0.7,
                max_tokens=256,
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
