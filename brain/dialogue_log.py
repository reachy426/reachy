"""Local JSONL dialogue history for debugging and the next session."""
from __future__ import annotations

import json
import logging
import os
from datetime import UTC, datetime
from pathlib import Path

from config import config

_KEEP = 18


def log_path() -> Path:
    return Path(config.dialogue_log).expanduser()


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


def recent_messages() -> list[dict]:
    try:
        lines = log_path().read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    except OSError:
        return []
    messages: list[dict] = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        user, reply = row.get("user"), row.get("reply")
        if row.get("status") == "complete" and isinstance(user, str) and isinstance(reply, str) and reply:
            messages.extend(({"role": "user", "content": user}, {"role": "assistant", "content": reply}))
    return messages[-_KEEP:]
