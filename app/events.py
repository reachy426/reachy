"""app/events.py — 事件总线 + stdout tee 环形日志。

事件统一结构 `{seq, t, type, data}`；seq 单调递增，供客户端补洞与去重。
`StdoutTee` 把会话里既有的 print 转成 `log` 事件（同时保留终端输出），
并按行解析少量既有状态行生成 `transcript` / `music` 事件。
"""

from __future__ import annotations

import asyncio
import re
import sys
import threading
import time
from collections import deque
from typing import Any, TextIO
from uuid import uuid4

_SECRET = re.compile(r"(?i)\b(?:bearer\s+|sk-|tvly-|dashscope-)[a-z0-9_.-]+")
_REPLY = re.compile(r"^\[REPLY\] (.+)$")
_GROOVE = re.compile(r"^\[GROOVE\] 曲风=(\S+)")
_STT = re.compile(r"^\[STT\] 转写：(.+)$")


def redact(text: str) -> str:
    return _SECRET.sub("[REDACTED]", text)


def level_of(line: str) -> str:
    if "Traceback" in line or "失败" in line or "[ERROR]" in line:
        return "error"
    if "不可用" in line or "降级" in line or "未启用" in line or "缺少" in line:
        return "warn"
    return "info"


class EventBus:
    """线程安全的广播总线：有界历史和有界订阅队列。"""

    def __init__(self, history: int = 800) -> None:
        self.bridge_id = uuid4().hex
        self._seq = 0
        self._history: deque[dict[str, Any]] = deque(maxlen=history)
        self._subs: set[asyncio.Queue] = set()
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def emit(self, event_type: str, **data: Any) -> dict[str, Any]:
        with self._lock:
            self._seq += 1
            event = {"seq": self._seq, "t": time.time(), "type": event_type, "data": data}
            self._history.append(event)
            loop = self._loop
            if loop is not None and not loop.is_closed():
                for queue in self._subs:
                    loop.call_soon_threadsafe(self._offer, queue, event)
        return event

    @staticmethod
    def _offer(queue: asyncio.Queue, event: dict[str, Any]) -> None:
        if queue.full():
            try:  # 丢最旧，宁可缺口也不阻塞生产者
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        queue.put_nowait(event)

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=4096)
        with self._lock:
            self._subs.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        with self._lock:
            self._subs.discard(queue)

    def since(self, seq: int = 0, limit: int = 400) -> list[dict[str, Any]]:
        with self._lock:
            rows = [e for e in self._history if e["seq"] > seq]
        return rows[-limit:] if limit > 0 else []

    def replay_after(self, cursor: int) -> tuple[int, int, list[dict[str, Any]]]:
        with self._lock:
            latest = self._seq
            oldest = self._history[0]["seq"] if self._history else latest + 1
            start = cursor if oldest - 1 <= cursor <= latest else oldest - 1
            return oldest, latest, [event for event in self._history if event["seq"] > start]

    @property
    def last_seq(self) -> int:
        return self._seq


class StdoutTee:
    """sys.stdout 代管：原样写出 + 逐行广播，并把关键状态行升级为结构化事件。"""

    def __init__(self, bus: EventBus, stream: TextIO | None = None) -> None:
        self._bus = bus
        self._stream = stream if stream is not None else sys.__stdout__
        self._buf = ""
        self._lock = threading.Lock()

    def write(self, text: str) -> int:
        with self._lock:
            stream = self._stream
            if stream is not None:
                try:
                    stream.write(text)
                except (OSError, ValueError):
                    self._stream = None
            self._buf += text
            lines = self._buf.split("\n")
            self._buf = lines.pop()
        for line in lines:
            self._publish(line)
        return len(text)

    def flush(self) -> None:
        with self._lock:
            if self._stream is not None:
                try:
                    self._stream.flush()
                except (OSError, ValueError):
                    self._stream = None

    def isatty(self) -> bool:
        """uvicorn/logging 会问；终端判定委托给原流。"""
        stream = self._stream
        return bool(stream is not None and getattr(stream, "isatty", lambda: False)())

    @property
    def encoding(self) -> str:
        return getattr(self._stream, "encoding", "utf-8") or "utf-8"

    def _publish(self, line: str) -> None:
        text = redact(line.rstrip())
        if not text:
            return
        self._bus.emit("log", level=level_of(text), line=text)
        if match := _REPLY.match(text):
            self._bus.emit("transcript", role="robot", text=match.group(1))
        elif match := _STT.match(text):
            self._bus.emit("transcript", role="user", text=match.group(1))
        elif match := _GROOVE.match(text):
            self._bus.emit("music", event="status", preset=match.group(1), line=text)
        elif text.startswith("[TAP] state="):
            status = text.removeprefix("[TAP] state=")
            if status in {"requesting", "streaming", "silent", "unavailable"}:
                self._bus.emit("music", event="tap", status=status)


class TeeQueue(asyncio.Queue):
    """把 FSM 的转写队列同时喂给事件总线，业务消费方不受影响。"""

    def __init__(self, bus: EventBus, maxsize: int = 0) -> None:
        super().__init__(maxsize)
        self._bus = bus

    def put_nowait(self, item: Any) -> None:
        super().put_nowait(item)
        turn, text = item if isinstance(item, tuple) and len(item) == 2 else (None, str(item))
        self._bus.emit("transcript", role="user", text=text, turn=turn)
