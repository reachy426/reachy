"""Local JSONL dialogue history for debugging and the next session."""
from __future__ import annotations

import json
import logging
import os
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

from config import config

_KEEP = 18
_BLOCK_SIZE = 64 * 1024


def log_path() -> Path:
    return Path(config.dialogue_log).expanduser()


def markdown_path() -> Path:
    return Path(config.dialogue_md).expanduser()


def _append_markdown(row: dict) -> None:
    """人可读的 Markdown 镜像：完整原文，不截断。"""
    path = markdown_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tag = "（被打断）" if row["status"] == "interrupted" else ""
    stamp = row["ts"].replace("T", " ").replace("+00:00", "Z")
    if not path.exists():
        path.write_text("# Reachy 对话记录\n\n> 由程序自动追加，完整原文未截断。\n", encoding="utf-8")
    with path.open("a", encoding="utf-8") as file:
        file.write(f"\n## {stamp} · turn {row['turn']} · {row['engine']}{tag}\n\n"
                   f"**你**：{row['user']}\n\n**小瑞**：{row['reply'] or '（无回复）'}\n")
        file.flush()


def append_turn(turn: int, engine: str, user: str, reply: str, interrupted: bool) -> None:
    path = log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {"ts": datetime.now(UTC).isoformat(timespec="seconds"), "turn": turn, "engine": engine,
           "user": user, "reply": reply, "status": "interrupted" if interrupted else "complete"}
    try:
        with path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")
            file.flush()
        os.chmod(path, 0o600)
    except OSError as exc:
        logging.getLogger(__name__).warning("Dialogue log failed (%s)", type(exc).__name__)
    try:
        _append_markdown(row)
    except OSError as exc:
        logging.getLogger(__name__).warning("Dialogue markdown failed (%s)", type(exc).__name__)


def _complete_lines(stream: BinaryIO) -> Iterator[bytes]:
    """Read newline-terminated records from the tail without rescanning long lines."""
    offset = stream.seek(0, os.SEEK_END)
    parts: list[bytes] = []
    terminated = False
    while offset:
        size = min(offset, _BLOCK_SIZE)
        offset -= size
        stream.seek(offset)
        block = stream.read(size)
        end = len(block)
        while (start := block.rfind(b"\n", 0, end)) != -1:
            if terminated:
                tail = block[start + 1:end]
                yield b"".join((tail, *reversed(parts))) if parts else tail
                parts.clear()
            terminated = True
            end = start
        if terminated and end:
            parts.append(block[:end])
    if parts:
        yield b"".join(reversed(parts))


def recent_messages() -> list[dict]:
    messages: list[dict] = []
    try:
        with log_path().open("rb") as stream:
            for line in _complete_lines(stream):
                try:
                    row = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(row, dict) or row.get("status") != "complete":
                    continue
                user, reply = row.get("user"), row.get("reply")
                if isinstance(user, str) and isinstance(reply, str) and reply:
                    messages.extend(({"role": "assistant", "content": reply},
                                     {"role": "user", "content": user}))
                    if len(messages) == _KEEP:
                        break
    except OSError:
        return []
    messages.reverse()
    return messages
