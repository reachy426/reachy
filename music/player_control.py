"""music/player_control.py — 语音点播/播放控制工具 + 开口降音恢复逻辑。"""

from __future__ import annotations

import subprocess
import urllib.parse

from config import config
from music import player_api
from music.metadata import request_refresh
from music.spotify import SpotifyError

PLAY_TRACK = {"type": "function", "function": {
    "name": "play_spotify_track",
    "description": "按歌名/歌手搜索并播放 Spotify 歌曲；用户说想听某首歌时调用。",
    "parameters": {"type": "object",
                   "properties": {"query": {"type": "string", "maxLength": 120},
                                  "artist": {"type": "string", "maxLength": 80}},
                   "required": ["query"], "additionalProperties": False},
}}
def _tool(name: str, description: str, properties: dict | None = None, required=()) -> dict:
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties or {},
                       "required": list(required), "additionalProperties": False}}}


NEXT_TRACK = _tool("next_track", "切到下一首。")
PREVIOUS_TRACK = _tool("previous_track", "回到上一首。")
PAUSE_PLAYBACK = _tool("pause_playback", "暂停当前播放。")
RESUME_PLAYBACK = _tool("resume_playback", "继续播放。")
SET_VOLUME = _tool("set_volume", "设置播放音量（0–100）。",
                   {"volume": {"type": "integer", "minimum": 0, "maximum": 100}}, ("volume",))
CONTROL_TOOLS = (NEXT_TRACK, PREVIOUS_TRACK, PAUSE_PLAYBACK, RESUME_PLAYBACK, SET_VOLUME)
CONTROL_PROMPT = ("用户要切歌/暂停/继续/调音量时分别调用 next_track、previous_track、"
                  "pause_playback、resume_playback、set_volume；结果以工具返回为准，不要编造。")
PLAY_PROMPT = ("用户想听某首歌或某位歌手时调用 play_spotify_track（query=歌名，artist 可选）；"
               "播放结果以工具返回为准，不要编造已播放。")

_STATE = {"ducked": False, "saved_volume": None, "paused": False, "controlled": False}


def control_mark() -> None:
    """本轮已执行播放控制：结束后不再覆盖用户的新状态。"""
    _STATE["controlled"] = True


def _no_api_message(action: str) -> str:
    return (f"未配置 Spotify Web API 授权，无法{action}；请配置 SPOTIFY_CLIENT_ID 并运行 "
            f"python -m music.spotify，或手动在本机 Spotify 操作。")


def _status_message(status: int, action: str) -> str:
    if status == 404:
        return f"{action}失败：没有可用的 Spotify 播放设备，请先打开 Spotify。"
    if status in (401, 403):
        return f"{action}失败：Spotify 授权不足或已过期，请重新运行 python -m music.spotify。"
    return f"{action}失败：Spotify 返回 HTTP {status}。"


def _run(action: str, fn) -> str:
    api = player_api.api()
    if api is None:
        return _no_api_message(action)
    try:
        status = fn(api)
    except (SpotifyError, PermissionError) as exc:
        return f"{action}失败：{exc}"
    if status not in (200, 202, 204):
        return _status_message(status, action)
    control_mark()
    request_refresh()
    return f"{action}成功。"


def next_track() -> str:
    return _run("切下一首", player_api.next_track)


def previous_track() -> str:
    return _run("回上一首", player_api.previous_track)


def pause_playback() -> str:
    return _run("暂停", player_api.pause)


def resume_playback() -> str:
    return _run("继续播放", player_api.resume)


def set_volume(volume: int) -> str:
    try:
        percent = max(0, min(100, int(volume)))
    except (TypeError, ValueError):
        return "音量需要 0–100 的整数。"
    api = player_api.api()
    if api is None:
        if player_api.applescript_volume(percent):
            control_mark()
            request_refresh()
            return f"音量已设为 {percent}%。"
        return _no_api_message("调整音量")
    try:
        status = player_api.set_volume(api, percent)
    except (SpotifyError, PermissionError) as exc:
        return f"调整音量失败：{exc}"
    if status not in (200, 202, 204):
        return _status_message(status, "调整音量")
    control_mark()
    request_refresh()
    return f"音量已设为 {percent}%。"


def play_track(query: str, artist: str | None = None) -> str:
    query = (query or "").strip()[:120]
    artist = (artist or "").strip()[:80] or None
    if not query:
        return "需要歌名或关键词才能搜索播放。"
    api = player_api.api()
    if api is None:
        term = f"{query} {artist}".strip() if artist else query
        try:
            subprocess.run(["open", "spotify:search:" + urllib.parse.quote(term)],
                           timeout=3.0, check=False)
        except (OSError, subprocess.SubprocessError):
            return "无法唤起本机 Spotify，请先安装并登录 Spotify。"
        return (f"已在本机 Spotify 打开「{term}」的搜索结果；未配置 Spotify Web API 授权，"
                "无法按歌名自动精准播放。配置 SPOTIFY_CLIENT_ID 并运行 python -m music.spotify 后可语音点播。")
    try:
        found = player_api.search(api, query, artist)
        if found is None:
            return f"没搜到「{query}」。换个关键词、检查拼写，或加上歌手名再试一次。"
        status = player_api.play_uri(api, found["uri"])
        if status not in (200, 202, 204):
            return _status_message(status, "播放")
    except (SpotifyError, PermissionError) as exc:
        return f"Spotify 暂时不可用：{exc}"
    control_mark()
    request_refresh()
    return f"已开始播放《{found['name']}》 - {found['artist']}"


def duck_on_speech() -> str:
    """用户开口：按配置降音或暂停（在后台线程执行）。"""
    if not config.music_duck_on_speech:
        return ""
    api = player_api.api()
    now = player_api.now_playing(api)
    if not now or not now.get("playing"):
        return ""
    _STATE.update(ducked=True, controlled=False, paused=False, saved_volume=now.get("volume"))
    if config.music_speech_action == "pause":
        ok = False
        if api is not None:
            try:
                ok = player_api.pause(api) in (200, 202, 204)
            except (SpotifyError, PermissionError):
                ok = False
        else:
            ok = player_api.applescript("pause")
        _STATE["paused"] = ok
        return "已暂停音乐。" if ok else "暂停失败：没有可用的 Spotify 控制通道。"
    saved = now.get("volume")
    if saved is None:
        return ""
    target = max(0, min(100, int(saved * config.music_duck_ratio)))
    _STATE["saved_volume"] = saved
    return set_volume(target)


def restore_after_turn() -> str:
    """本轮结束：未被播放控制覆盖时恢复开口前的音量/播放状态。"""
    if not _STATE["ducked"]:
        return ""
    saved, paused, controlled = _STATE["saved_volume"], _STATE["paused"], _STATE["controlled"]
    _STATE.update(ducked=False, controlled=False, paused=False, saved_volume=None)
    if controlled:
        return ""
    api = player_api.api()
    if paused:
        try:
            ok = (player_api.resume(api) in (200, 202, 204)) if api else player_api.applescript("play")
        except (SpotifyError, PermissionError):
            ok = False
        if ok:
            request_refresh()
        return "已恢复播放。" if ok else "恢复播放失败。"
    if saved is not None:
        message = set_volume(saved)
        _STATE["controlled"] = False
        return message
    return ""
