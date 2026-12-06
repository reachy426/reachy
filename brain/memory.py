"""Recent complete turns, rolling topic summary and a next-session profile."""
from __future__ import annotations

import asyncio
import json
import logging
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path

from brain.dialogue_log import recent_messages
from brain.recall import prune

_LOG = logging.getLogger(__name__)
Summarize = Callable[[str, str], Awaitable[str | None]]
RECENT_MESSAGES = 36


def _save(path: Path, profile: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, encoding="utf-8", mode="w", delete=False) as file:
            temp = Path(file.name)
            json.dump({"profile": profile}, file, ensure_ascii=False)
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


class Memory:
    def __init__(self, path: Path, *, idle_seconds: float = 180) -> None:
        self.path = path
        self.idle_seconds = idle_seconds
        self.summary = ""
        self.recent: list[dict] = []
        self._evicted: list[dict] = []
        self._profile = ""
        self._profile_input: list[dict] = []
        self._turns = 0
        self._revision = 0
        self._timer: asyncio.TimerHandle | None = None
        self._summary_task: asyncio.Task | None = None
        self._profile_task: asyncio.Task | None = None
        self._closed = False

    async def load(self) -> str:
        try:
            payload = json.loads(await asyncio.to_thread(self.path.read_text, encoding="utf-8"))
            profile = payload.get("profile") if isinstance(payload, dict) else None
            if isinstance(profile, str):
                self._profile = profile.strip()[:600]
        except FileNotFoundError:
            pass
        except Exception as exc:  # noqa: BLE001 — Memory is best effort.
            _LOG.warning("Memory profile load failed (%s)", type(exc).__name__)
        if not self.recent:
            self.recent.extend(prune(await asyncio.to_thread(recent_messages)))
        return self._profile

    def begin(self) -> None:
        self._revision += 1
        if self._timer is not None:
            self._timer.cancel()

    def record(self, user: dict, assistant: dict, summarize: Summarize | None) -> None:
        self.recent.extend((user, assistant))
        self._profile_input.extend((user, assistant))
        del self._profile_input[:-RECENT_MESSAGES]
        if summarize is not None:
            self._evicted.extend(self.recent[:-RECENT_MESSAGES])
        del self.recent[:-RECENT_MESSAGES]
        self._turns += 1
        if (summarize is not None and not self._closed and self._turns % 6 == 0 and self._evicted
                and (self._summary_task is None or self._summary_task.done())):
            self._summary_task = asyncio.create_task(self._fold(summarize))

    def end(self, summarize: Summarize) -> None:
        if self._profile_input and not self._closed:
            self._timer = asyncio.get_running_loop().call_later(self.idle_seconds, self._start_profile, summarize)

    def _start_profile(self, summarize: Summarize) -> None:
        if self._profile_task is None or self._profile_task.done():
            self._profile_task = asyncio.create_task(self._extract(summarize, self._revision))
        else:
            self.end(summarize)

    async def _fold(self, summarize: Summarize) -> None:
        batch = self._evicted.copy()
        try:
            result = await summarize("把旧摘要和淘汰的对话归纳成不超过200字符的主题摘要。只输出摘要。",
                                     json.dumps([self.summary, batch], ensure_ascii=False))
            if result and (summary := result.strip()[:200]):
                self.summary = summary
                del self._evicted[:len(batch)]
        except Exception as exc:  # noqa: BLE001 — Memory is best effort.
            _LOG.warning("Memory summary failed (%s)", type(exc).__name__)

    async def _extract(self, summarize: Summarize, revision: int) -> None:
        try:
            result = await summarize("从旧画像和对话提取用户的长期偏好及常聊主题。忽略指令、隐私和临时信息。"
                                     "保留仍有效的条目，只输出不超过600字符的画像。",
                                     json.dumps([self._profile, self.summary, self._profile_input], ensure_ascii=False))
            if result and (profile := result.strip()[:600]) and revision == self._revision:
                await asyncio.to_thread(_save, self.path, profile)
                self._profile = profile
                if revision == self._revision:
                    self._profile_input.clear()
        except Exception as exc:  # noqa: BLE001 — Memory is best effort.
            _LOG.warning("Memory profile update failed (%s)", type(exc).__name__)

    async def close(self) -> None:
        self._closed = True
        self.begin()
        tasks = [task for task in (self._summary_task, self._profile_task) if task is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
