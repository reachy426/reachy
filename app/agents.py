"""Agent proposals and approval. Real execution is not enabled without verified isolation."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
PROVIDERS = {"pi": "Pi", "codex": "Codex CLI", "dsh": "DeepSeek Harness", "opencode": "OpenCode"}
_VOICE = re.compile(r"^(?:交给|交給|请|請)(pi|codex(?: cli)?|dsh|deepseek harness|opencode)[：:，, ]+(.*)$", re.IGNORECASE)
_LOCKED = "真实 Agent 尚未通过隔离验证，不能运行。"


def executable(provider: str) -> str | None:
    extra = f"{Path.home() / '.pi/agent/bin'}:{Path.home() / '.local/bin'}:/opt/homebrew/bin"
    return shutil.which(provider, path=f"{os.environ.get('PATH', os.defpath)}:{extra}")


class AgentRunner:
    def __init__(self, *, fake: bool = False) -> None:
        self.fake = fake
        self.job: dict[str, str] | None = None

    def enabled(self) -> bool:
        return self.fake and os.getenv("REACHY_AGENT_ENABLED") == "1" and os.getenv("REACHY_OFFLINE") != "1"

    def snapshot(self):
        return {"enabled": self.enabled(), "simulated": self.fake, "workspace": str(ROOT), "job": self.job,
                "providers": [{"id": key, "name": name, "available": self.fake,
                               "installed": not self.fake and executable(key) is not None}
                              for key, name in PROVIDERS.items()]}

    def offer(self, provider: str, prompt: str) -> dict[str, str]:
        if not self.fake:
            raise ValueError(_LOCKED)
        if not self.enabled():
            raise ValueError("Agent 未启用，或当前处于离线模式")
        if provider not in PROVIDERS or not 1 <= len(prompt.strip()) <= 2000:
            raise ValueError("请选择 Agent，并填写 1–2000 字的任务")
        if self.job and self.job["status"] == "pending":
            raise ValueError("先确认或取消已有任务")
        self.job = {"id": uuid4().hex, "provider": provider, "prompt": prompt.strip(), "status": "pending", "result": ""}
        return self.job

    def voice(self, text: str) -> str | None:
        if not (match := _VOICE.fullmatch(text.strip())):
            return None
        label, prompt = match.groups()
        provider = {"deepseek harness": "dsh", "codex cli": "codex"}.get(label.lower(), label.lower())
        try:
            self.offer(provider, prompt)
        except ValueError as exc:
            return str(exc)
        return f"已把任务放到 Agent 面板，确认后模拟交给{PROVIDERS[provider]}。"

    def approve(self, job_id: str) -> None:
        if not self.fake:
            raise ValueError(_LOCKED)
        job = self.job
        if not self.enabled() or job is None or job["id"] != job_id or job["status"] != "pending":
            raise ValueError("确认的任务已经失效，或 Agent 已禁用")
        job.update(status="done", result="假后端：未调用 Agent 或网络。")

    async def cancel(self) -> None:
        if self.job and self.job["status"] == "pending":
            self.job["status"] = "cancelled"
