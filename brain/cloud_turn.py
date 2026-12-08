"""Cloud turn timing and one round of streamed function calling."""
from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing

from brain import music as music_mode
from brain import tags, vision_tool
from brain.chat_api import CloudClient, CloudStreamError
from brain.cloud_retry import is_transient, retry_delay
from brain.dsml import DSMLFilter
from brain.search import SEARCH_UNAVAILABLE
from config import Settings
from music import player_control


def _accumulate(calls: dict[int, dict], deltas: list[dict]) -> None:
    for delta in deltas:
        index = delta.get("index", 0)
        if not isinstance(index, int) or index not in range(4):
            raise CloudStreamError("invalid tool index")
        call = calls.setdefault(index, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
        call["id"] += delta.get("id") or ""
        for field in ("name", "arguments"):
            call["function"][field] += (delta.get("function") or {}).get(field) or ""
        if len(call["id"]) > 128 or any(len(s) > 4096 for s in call["function"].values()):
            raise CloudStreamError("oversized tool call")


def _flag(call: dict) -> bool:
    """空参数/坏 JSON 一律视为启用：模型常把无参调用当开关。"""
    raw = (call["function"].get("arguments") or "").strip()
    try:
        parsed = json.loads(raw) if raw else {}
    except ValueError:
        return True
    if not isinstance(parsed, dict) or "enabled" not in parsed:
        return True
    return bool(parsed["enabled"])


def _json_args(call: dict) -> dict:
    raw = (call["function"].get("arguments") or "").strip()
    try:
        parsed = json.loads(raw) if raw else {}
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _query(call: dict) -> str:
    """取工具的第一个字符串参数（web_search.query / see_camera.question）。"""
    name = call["function"]["name"]
    field = {"web_search": "query", "see_camera": "question"}.get(name)  # set_music_mode 用 _flag
    if field is None:
        return ""
    try:
        parsed = json.loads(call["function"]["arguments"])
    except ValueError:
        return ""
    value = parsed.get(field) if isinstance(parsed, dict) else None
    return value.strip() if isinstance(value, str) and 0 < len(value) <= 300 else ""


_CONTROL_FNS = {"next_track": player_control.next_track,
                "previous_track": player_control.previous_track,
                "pause_playback": player_control.pause_playback,
                "resume_playback": player_control.resume_playback}


async def _timed(chunks: AsyncGenerator, settings: Settings, actions: bool, *,
                 calls: dict[int, dict] | None = None,
                 on_search: Callable[[], None] | None = None) -> AsyncGenerator[str, None]:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + settings.cloud_first_token_timeout
    prefix = ""
    dsml = DSMLFilter()
    visible = progress = False
    tool_wait = max(settings.cloud_stall_timeout, settings.web_search_timeout,
                    settings.vlm_timeout) + 1.5  # 工具期取最慢工具 + 余量
    async with aclosing(chunks):
        while True:
            if visible:
                read_deadline = loop.time() + settings.cloud_stall_timeout
            elif progress:  # 工具参数正在流式到达，不能被普通 stall 提前截断
                read_deadline = loop.time() + tool_wait
            else:
                read_deadline = deadline
            try:
                async with asyncio.timeout_at(read_deadline):
                    delta = await anext(chunks)
            except StopAsyncIteration:
                if tail := dsml.finish():
                    yield tail
                    return
                if not (visible or progress or (actions and tags.split(prefix)[1])):
                    raise CloudStreamError("DeepSeek returned no visible text") from None
                return
            if isinstance(delta, dict):
                if calls is not None and (parts := delta.get("tool_calls")):
                    progress = True
                    if not calls and on_search is not None:
                        on_search()
                    try:
                        _accumulate(calls, parts)
                    except (AttributeError, TypeError) as exc:
                        raise CloudStreamError("invalid tool delta") from exc
                delta = delta.get("content")
            if isinstance(delta, str) and (delta := dsml.feed(delta)):
                if not visible:
                    prefix += delta
                    visible = bool(tags.strip(prefix))
                yield delta


async def timed_cloud(cloud: CloudClient, messages: list[dict], settings: Settings, actions: bool,
                      on_search: Callable[[], None] | None, *, evidence: list[dict] | None = None) -> AsyncGenerator[str, None]:
    search = getattr(cloud, "search", None)
    tools = cloud.tools() if hasattr(cloud, "tools") else []
    tools = tools if isinstance(tools, list) else []  # 测试替身/旧客户端 → 纯文本路径
    if not tools:
        async with aclosing(_timed(cloud.stream(messages), settings, actions)) as chunks:
            async for text in chunks:
                yield text
        return
    if evidence:
        async with aclosing(_timed(cloud.events([*messages, *evidence], tools, final=True), settings, actions)) as chunks:
            async for text in chunks:
                yield text
        return
    calls: dict[int, dict] = {}
    preamble: list[str] = []
    async with aclosing(_timed(cloud.events(messages, tools), settings, actions,
                               calls=calls, on_search=on_search)) as chunks:
        async for text in chunks:
            preamble.append(text)
            yield text
    if not calls:
        return
    ordered = [calls[i] for i in sorted(calls)]
    if any(not c["id"] or not c["function"]["name"] for c in ordered):
        raise CloudStreamError("incomplete tool call")
    query = _query(ordered[0])
    print(f"[TOOL] 调用 {ordered[0]['function']['name']} {query[:40] or '(空参数)'}", flush=True)
    name = ordered[0]["function"]["name"]
    if name == "play_spotify_track":
        args = _json_args(ordered[0])
        print(f"[TOOL] 调用 play_spotify_track {args.get('query', '')!r}", flush=True)
        result = await asyncio.to_thread(player_control.play_track, args.get("query", ""),
                                         args.get("artist"))
    elif name == "set_volume":
        args = _json_args(ordered[0])
        print("[TOOL] 调用 set_volume", flush=True)
        result = await asyncio.to_thread(player_control.set_volume, args.get("volume", 0))
    elif name in _CONTROL_FNS:
        print(f"[TOOL] 调用 {name}", flush=True)
        result = await asyncio.to_thread(_CONTROL_FNS[name])
    elif name == "set_music_mode":
        print(f"[TOOL] 调用 set_music_mode enabled={_flag(ordered[0])}", flush=True)
        result = music_mode.music.set(_flag(ordered[0]))
    elif ordered[0]["function"]["name"] == "see_camera":
        result = await vision_tool.look(query)
    else:
        result = await search.lookup(query) if query and search is not None else SEARCH_UNAVAILABLE
    results = [{"role": "tool", "tool_call_id": c["id"], "content": result if i == 0 else SEARCH_UNAVAILABLE}
               for i, c in enumerate(ordered)]
    assistant = {"role": "assistant", "tool_calls": ordered, "content": "".join(preamble) or None}
    if evidence is not None:
        evidence.extend((assistant, *results))
    followup = cloud.events([*messages, assistant, *results], tools, final=True)
    async with aclosing(_timed(followup, settings, actions)) as chunks:
        async for text in chunks:
            yield text


async def resilient_cloud(cloud: CloudClient, messages: list[dict], settings: Settings, actions: bool,
                          on_search: Callable[[], None] | None) -> AsyncGenerator[str, None]:
    """瞬时断连在本轮内最多重试一次；已经吐字则不重试，避免重复播报。"""
    evidence: list[dict] = []
    for attempt in (1, 2):
        emitted = False
        try:
            async with aclosing(timed_cloud(cloud, messages, settings, actions, on_search, evidence=evidence)) as chunks:
                async for text in chunks:
                    emitted = True
                    yield text
            return
        except CloudStreamError:
            raise
        except Exception as exc:
            if emitted or attempt == 2 or not is_transient(exc):
                raise
            delay = retry_delay(exc, 1, settings)
            print(f"[CLOUD] 连接中断({type(exc).__name__})，{delay:.1f}s 后本轮重试", flush=True)
            await asyncio.sleep(delay)
