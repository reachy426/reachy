"""brain/music_intent.py — 听歌模式文本意图：歌词丢弃、控制直执、提问交 LLM。"""

from __future__ import annotations

import asyncio
import time

from brain.music import music
from music import player_control

_CONTROL = {"next": player_control.next_track,
            "previous": player_control.previous_track,
            "pause": player_control.pause_playback,
            "resume": player_control.resume_playback}


def _execute(fsm, verdict: str) -> None:
    music.exit_by_user(f"播放控制 {verdict}")
    if verdict.startswith("volume_set:"):
        task = asyncio.to_thread(player_control.set_volume, int(verdict.split(":", 1)[1]))
    elif verdict == "volume_up":
        task = asyncio.to_thread(player_control.adjust_volume, 20)
    elif verdict == "volume_down":
        task = asyncio.to_thread(player_control.adjust_volume, -20)
    else:
        task = asyncio.to_thread(_CONTROL[verdict])
    print(f"[MUSIC] 执行 {verdict}", flush=True)
    fsm.overlay.trigger("nod", time.monotonic())
    asyncio.create_task(task)


def handle(fsm, text: str) -> bool:
    """返回 True 表示该句已在本地处理（不再送 LLM）。"""
    if not music.enabled:
        return False
    verdict = music.classify(text)
    if verdict == "lyrics":
        print(f"[MUSIC] 忽略歌词片段：{text}", flush=True)
        return True
    if verdict == "switch":
        music.switch_style()
        return True
    if verdict == "stop":
        music.exit_by_user("停止音乐")
        asyncio.create_task(asyncio.to_thread(player_control.pause_playback))
        fsm.overlay.trigger("nod", time.monotonic())
        return True
    if verdict in _CONTROL or verdict.startswith("volume_set:"):
        _execute(fsm, verdict)
        return True
    music.exit_by_user("用户指令")  # 提问/唤醒：退出并把该句交给 LLM
    return False
