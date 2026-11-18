"""brain/llm.py — 流式对话（httpx SSE，全异步）：DeepSeek / 本地 OpenAI 兼容服务。"""

from __future__ import annotations

import json
import os
import re
from typing import AsyncIterator

import httpx

DEFAULT_BASE_URL = "https://api.deepseek.com"
_SENT_END = re.compile(r"[。！？!?.\n]")  # 句末标点，用于流式分句
MODEL = "deepseek-chat"
MAX_HISTORY_MESSAGES = 12  # 最近 6 轮对话（12 条 user/assistant）
SYSTEM_PROMPT = (
    "你是 Reachy，一只可爱的桌面机器人，精通中文、英文和日语。"
    "用户用什么语言提问，就用同一种语言自然、口语化地回复，不要拒绝说日语。"
    "仅允许使用中文、英文或日语回复；若遇到其他语种或疑似乱码，一律用中文礼貌追问。"
    "回答简洁自然，可以完整表达多句话，不要用 Markdown、代码块或列表。"
)


class DeepSeekChat:
    """流式 SSE 对话，滑动窗口上下文。支持 DeepSeek 与本地 OpenAI 兼容服务（LM Studio/Ollama）。"""

    def __init__(self, api_key: str | None = None, model: str | None = None, base_url: str | None = None) -> None:
        self.api_key = api_key or os.environ.get("DEEPSEEK_API_KEY")
        if not self.api_key:
            raise RuntimeError("未设置 DEEPSEEK_API_KEY 环境变量，无法调用 LLM")
        self.model = model or os.environ.get("LLM_MODEL", MODEL)
        self.base_url = (base_url or os.environ.get("LLM_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self._messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]

    async def stream(self, user_text: str) -> AsyncIterator[str]:
        """流式返回 assistant 增量文本。"""
        self._messages.append({"role": "user", "content": user_text})
        payload = {
            "model": self.model,
            "messages": self._messages,
            "stream": True,
            "temperature": 0.7,
            "max_tokens": 256,
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        collected = ""
        url = f"{self.base_url}/chat/completions"
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0)) as client:
                async with client.stream("POST", url, json=payload, headers=headers) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            obj = json.loads(data)
                            delta = obj["choices"][0]["delta"].get("content", "")
                        except (json.JSONDecodeError, KeyError, IndexError):
                            continue
                        if delta:
                            collected += delta
                            yield delta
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
