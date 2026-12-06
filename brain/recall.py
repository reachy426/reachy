"""brain/recall.py — 过滤历史里的工具降级话术，避免旧失败永久压制 Tool Calling。

只影响送给模型的上下文，不改写 `~/.reachy-mini/dialogue.jsonl` 原始日志。
"""

from __future__ import annotations

# 助手回复里出现这些短语，说明当时工具/相机/搜索临时不可用，不代表现在也不行。
FAILURE_MARKERS = (
    "没画面", "没有画面", "看不到", "摄像头没", "摄像头不可用", "摄像头未",
    "相机没", "相机不可用", "没通", "视觉不可用",
    "搜索不可用", "搜索没通", "查不到", "no picture", "camera unavailable",
    "search unavailable", "cannot see",
)
FAILURE_REPLY = "（上一次视觉/搜索失败，已从上下文移除）"


def is_tool_failure(text: str) -> bool:
    folded = " ".join(str(text).split()).casefold()
    return any(marker.casefold() in folded for marker in FAILURE_MARKERS)


def prune(messages: list[dict]) -> list[dict]:
    """丢弃含降级话术的 assistant 消息；system/user 与正常回复原样保留。"""
    kept: list[dict] = []
    for message in messages:
        if message.get("role") == "assistant" and is_tool_failure(message.get("content") or ""):
            continue
        kept.append(message)
    return kept
