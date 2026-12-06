"""music/player_api.py — Spotify 播放控制底层（Web API 优先，AppleScript 兜底）。

Web API 统一处理 401（SpotifyWebApi 内部刷新）与 404（无活跃设备→选设备重试一次）。
AppleScript 只做本机 Spotify/Music 的基础控制，结果如实返回，不假成功。
"""

from __future__ import annotations

import subprocess

from config import config
from music.spotify import SpotifyWebApi


def api() -> SpotifyWebApi | None:
    client_id = config.spotify_client_id.strip()
    return SpotifyWebApi(client_id) if client_id else None


def pick_device(api_obj: SpotifyWebApi) -> str | None:
    _status, payload = api_obj._call("GET", "/me/player/devices", allow_404=True)
    devices = [d for d in (payload.get("devices") or []) if isinstance(d, dict)]
    return (next((d.get("id") for d in devices if d.get("is_active")), None)
            or next((d.get("id") for d in devices if d.get("id")), None))


def call(api_obj: SpotifyWebApi, method: str, path: str, *, params: dict | None = None,
         body: dict | None = None) -> int:
    """返回 HTTP 状态；404 时挑可用设备重试一次。"""
    status, _ = api_obj._call(method, path, params=params, body=body, allow_404=True)
    if status == 404:
        device = pick_device(api_obj)
        if device is None:
            return 404
        retry_params = dict(params or {}, device_id=device)
        status, _ = api_obj._call(method, path, params=retry_params, body=body, allow_404=True)
    return status


def search(api_obj: SpotifyWebApi, query: str, artist: str | None) -> dict | None:
    texts = [f'track:"{query}" artist:"{artist}"', query] if artist else [query]
    for text in texts:
        _s, payload = api_obj._call("GET", "/search",
                                    params={"q": text, "type": "track", "limit": 1},
                                    allow_404=True)
        items = (payload.get("tracks") or {}).get("items") or []
        if items:
            item = items[0]
            artists = item.get("artists") or [{}]
            return {"uri": item.get("uri", ""), "name": item.get("name", ""),
                    "artist": artists[0].get("name", "")}
    return None


def play_uri(api_obj: SpotifyWebApi, uri: str) -> int:
    return call(api_obj, "PUT", "/me/player/play", body={"uris": [uri]})


def pause(api_obj: SpotifyWebApi) -> int:
    return call(api_obj, "PUT", "/me/player/pause")


def resume(api_obj: SpotifyWebApi) -> int:
    return call(api_obj, "PUT", "/me/player/play")


def next_track(api_obj: SpotifyWebApi) -> int:
    return call(api_obj, "POST", "/me/player/next")


def previous_track(api_obj: SpotifyWebApi) -> int:
    return call(api_obj, "POST", "/me/player/previous")


def set_volume(api_obj: SpotifyWebApi, percent: int) -> int:
    return call(api_obj, "PUT", "/me/player/volume",
                params={"volume_percent": max(0, min(100, int(percent)))})


def now_playing(api_obj: SpotifyWebApi | None = None) -> dict | None:
    """返回 {playing, volume, name, artist}；优先 Web API，否则 AppleScript。"""
    if api_obj is not None:
        _status, payload = api_obj._call("GET", "/me/player", allow_404=True)
        item = payload.get("item") or {}
        device = payload.get("device") or {}
        if not item and not payload:
            return None
        artists = item.get("artists") or [{}]
        return {"playing": bool(payload.get("is_playing")),
                "volume": device.get("volume_percent"),
                "name": item.get("name", ""),
                "artist": artists[0].get("name", "")}
    return _applescript_now()


def _osascript(script: str) -> str:
    try:
        return subprocess.run(["osascript", "-e", script], capture_output=True, text=True,
                              timeout=3.0, check=False).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _applescript_now() -> dict | None:
    for player in ("Spotify", "Music"):
        script = (f'if application "{player}" is not running then return ""\n'
                  f'tell application "{player}" to return (player state as text) & "|" & sound volume')
        out = _osascript(script)
        if "|" in out:
            state, _, volume = out.partition("|")
            if state in ("playing", "paused"):
                return {"playing": state == "playing",
                        "volume": int(volume) if volume.strip().isdigit() else None,
                        "name": "", "artist": ""}
    return None


def applescript(script_body: str) -> bool:
    """对 Spotify/Music 依次尝试一段 AppleScript，成功返回 True。"""
    for player in ("Spotify", "Music"):
        script = (f'if application "{player}" is not running then return "missing"\n'
                  f'tell application "{player}"\n{script_body}\nend tell\nreturn "ok"')
        if _osascript(script) == "ok":
            return True
    return False


def applescript_volume(percent: int) -> bool:
    return applescript(f"set sound volume to {max(0, min(100, int(percent)))}")
