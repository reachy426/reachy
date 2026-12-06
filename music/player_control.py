"""music/player_control.py — 语音点播：search → play（Web API），无 token 走 AppleScript 提示。"""

from __future__ import annotations

import subprocess
import urllib.parse

from config import config
from music.spotify import SpotifyError, SpotifyWebApi

PLAY_TRACK = {"type": "function", "function": {
    "name": "play_spotify_track",
    "description": "按歌名/歌手搜索并播放 Spotify 歌曲；用户说想听某首歌时调用。",
    "parameters": {"type": "object",
                   "properties": {"query": {"type": "string", "maxLength": 120},
                                  "artist": {"type": "string", "maxLength": 80}},
                   "required": ["query"], "additionalProperties": False},
}}
PLAY_PROMPT = ("用户想听某首歌或某位歌手时调用 play_spotify_track（query=歌名，artist 可选）；"
               "播放结果以工具返回为准，不要编造已播放。")


def _api() -> SpotifyWebApi | None:
    client_id = config.spotify_client_id.strip()
    return SpotifyWebApi(client_id) if client_id else None


def _search(api: SpotifyWebApi, query: str, artist: str | None) -> dict | None:
    texts = [f'track:"{query}" artist:"{artist}"', query] if artist else [query]
    for text in texts:
        _status, payload = api._call("GET", "/search",
                                     params={"q": text, "type": "track", "limit": 1},
                                     allow_404=True)
        items = (payload.get("tracks") or {}).get("items") or []
        if items:
            item = items[0]
            artists = item.get("artists") or [{}]
            return {"uri": item.get("uri", ""), "name": item.get("name", ""),
                    "artist": artists[0].get("name", "")}
    return None


def _play(api: SpotifyWebApi, uri: str) -> tuple[bool, str]:
    status, _ = api._call("PUT", "/me/player/play", body={"uris": [uri]}, allow_404=True)
    if status == 404:  # 无活跃设备：挑一个可用设备重试一次
        _s, payload = api._call("GET", "/me/player/devices", allow_404=True)
        devices = [d for d in (payload.get("devices") or []) if isinstance(d, dict)]
        device_id = next((d.get("id") for d in devices if d.get("is_active")), None) \
            or next((d.get("id") for d in devices if d.get("id")), None)
        if not device_id:
            return False, "没有可用的 Spotify 播放设备，请先在本机打开 Spotify 再试。"
        status, _ = api._call("PUT", "/me/player/play", params={"device_id": device_id},
                              body={"uris": [uri]}, allow_404=True)
        if status == 404:
            return False, "Spotify 播放设备未响应，请手动打开 Spotify 后再试。"
    return True, ""


def _applescript_search(query: str, artist: str | None) -> str:
    term = f"{query} {artist}".strip() if artist else query
    url = "spotify:search:" + urllib.parse.quote(term)
    try:
        subprocess.run(["open", url], timeout=3.0, check=False)
    except (OSError, subprocess.SubprocessError):
        return "无法唤起本机 Spotify，请先安装并登录 Spotify。"
    return (f"已在本机 Spotify 打开「{term}」的搜索结果；未配置 Spotify Web API 授权，"
            "无法按歌名自动精准播放。配置 SPOTIFY_CLIENT_ID 并运行 python -m music.spotify 后可语音点播。")


def play_track(query: str, artist: str | None = None) -> str:
    """同步阻塞实现：调用方必须放到线程/异步执行，勿进 50Hz 主循环。"""
    query = (query or "").strip()[:120]
    artist = (artist or "").strip()[:80] or None
    if not query:
        return "需要歌名或关键词才能搜索播放。"
    api = _api()
    if api is None:
        return _applescript_search(query, artist)
    try:
        found = _search(api, query, artist)
        if found is None:
            return f"没搜到「{query}」，换一个歌名或加上歌手名试试。"
        ok, detail = _play(api, found["uri"])
        if not ok:
            return detail
        return f"已开始播放《{found['name']}》 - {found['artist']}"
    except (SpotifyError, PermissionError) as exc:
        return f"Spotify 暂时不可用：{exc}"
