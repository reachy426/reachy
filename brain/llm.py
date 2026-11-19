"""brain/llm.py — 本地 MLX 流式对话（AsyncOpenAI 连 mlx_lm.server 的 OpenAI 兼容端点，无云 Key）。"""

from __future__ import annotations

import os
import re
import socket
from datetime import datetime
from typing import AsyncIterator

from openai import AsyncOpenAI

from brain.hallucination import strip_hallucinations
from config import config

_SENT_END = re.compile(r"[。！？!?.\n]")  # 句末标点，用于流式分句
_NORM = re.compile(r"[\s。！？!?，,、.；;：:\"'“”]+")
_WEEK = "一二三四五六日"
MAX_HISTORY_MESSAGES = 16       # 最近 8 轮
SYSTEM_PROMPT = (
    "你是小瑞，一只桌面机器人。用户用中文或英文，你就用同一种语言口语回复。名字是小瑞。"
    "只回答用户这一句，不要主动另起话题，也不要复述上一句。"
    "每次自然口语回复 2–3 句，简短像真人聊天，不要用 Markdown、代码块或列表。"
    "禁止说“语料库饱和”“知识库已满”“无法回答”“无法处理”等系统推辞话术；不会就说不知道，但仍要自然回应。"
    "不要说 ready to chat 这种客服套话，也不要接着编没有意义的词。"
    "\n/no_think"
)


class MLXChat:
    """流式对话：AsyncOpenAI → mlx_lm.server OpenAI 兼容端点。滑动窗口上下文。"""

    def __init__(self, base_url: str | None = None, model: str | None = None) -> None:
        self.base_url = (base_url or os.environ.get("LLM_BASE_URL") or config.llm_base_url).rstrip("/")
        self.model = model or os.environ.get("LLM_MODEL") or config.llm_model
        self._messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
        self._client = AsyncOpenAI(api_key="mlx", base_url=self.base_url, timeout=60.0)

    def _extra(self) -> dict:
        """关闭思考 + 惩罚复读，防止 thinking 块泄漏进语音、2B 模型复读。"""
        return {
            "chat_template_kwargs": {"enable_thinking": False},
            "repetition_penalty": 1.1,
        }

    def _outbound(self) -> list[dict]:
        """请求里只附本机时钟。存进历史的原文不动，避免时间被写死。"""
        msgs = [dict(m) for m in self._messages]
        if msgs and msgs[0]["role"] == "system":
            msgs[0]["content"] = f"{msgs[0]['content']}\n{_machine_status()}"
        return msgs

    def _prior_norm(self) -> str:
        said = "".join(m["content"] for m in self._messages[:-1] if m["role"] == "assistant")
        return _NORM.sub("", said).casefold()

    async def warmup(self) -> None:
        """预热模型。失败不挡启动。"""
        await self._warm_model()

    async def _warm_model(self) -> None:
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
        if _dup_user(user_text, self._messages):
            print("[LLM] 忽略与上一轮高度重复的输入", flush=True)
            return
        self._messages.append({"role": "user", "content": user_text})
        collected = ""
        try:
            resp = await self._client.chat.completions.create(
                model=self.model,
                messages=self._outbound(),
                stream=True,
                temperature=0.75,
                presence_penalty=0.6,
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
            if cleaned and not _is_echo(cleaned, self._prior_norm()):
                self._messages.append({"role": "assistant", "content": cleaned})
            elif self._messages and self._messages[-1].get("role") == "user":
                if cleaned:
                    print("[LLM] 跳过重复回复", flush=True)
                self._messages.pop()
            if len(self._messages) > MAX_HISTORY_MESSAGES + 1:
                self._messages = [self._messages[0]] + self._messages[-MAX_HISTORY_MESSAGES:]

    async def stream_sentences(self, user_text: str) -> AsyncIterator[str]:
        """流式返回完整句子。和最近几轮说过的话相同则不念。"""
        buf, prior, spoken = "", "", 0
        async for delta in self.stream(user_text):
            if spoken >= 3:
                break
            if not prior:
                prior = self._prior_norm()
            buf += delta
            while spoken < 3:
                m = _SENT_END.search(buf)
                if not m:
                    break
                idx = m.end()
                seg = strip_hallucinations(buf[:idx].strip())
                buf = buf[idx:]
                if len(seg) >= 3 and not _is_echo(seg, prior):
                    spoken += 1
                    yield seg
        tail = strip_hallucinations(buf.strip())
        if spoken < 3 and tail and not _is_echo(tail, prior):
            yield tail


def _machine_status() -> str:
    """每轮现读本机时钟。模型训练截止在 2024，不注入就会编造日期。"""
    now = datetime.now().astimezone()
    clock = f"{now:%Y年%m月%d日}星期{_WEEK[now.weekday()]} {now:%H:%M}"
    return (
        f"本机状态：{socket.gethostname()}，本地时间 {clock} {now.tzname() or ''}。"
        "问日期、时间或这台电脑时只根据这句回答，不要编造。"
    )


def _is_echo(text: str, prior_norm: str) -> bool:
    cur = _NORM.sub("", text).casefold()
    return len(cur) >= 4 and bool(prior_norm) and cur in prior_norm


def _dup_user(text: str, messages: list[dict]) -> bool:
    """与上一轮用户输入高度重复则忽略，避免把回声/重复句反复写入历史。"""
    if not messages or messages[-1].get("role") != "user":
        return False
    cur = _NORM.sub("", text).casefold()
    last = _NORM.sub("", messages[-1]["content"]).casefold()
    return bool(cur) and (cur == last or (len(cur) >= 2 and (cur in last or last in cur)))
