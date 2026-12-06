"""music/bpm_lookup.py — Deezer 公开接口查一次静态 BPM（stdlib urllib，仅后台线程）。

同曲签名内存缓存，超时/查不到/`bpm=0` 都返回 None，静默退回纯 DSP 估算。
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request

BASE = "https://api.deezer.com"
TIMEOUT = 3.0
_CACHE: dict[str, float | None] = {}


def _get(url: str, opener) -> dict:
    with opener(url, timeout=TIMEOUT) as response:
        payload = response.read()
    return json.loads(payload.decode("utf-8") or "{}")


def lookup(artist: str, name: str, *, opener=urllib.request.urlopen) -> float | None:
    """按 (artist, name) 查 Deezer BPM；失败/无结果返回 None 并缓存。"""
    key = f"{(artist or '').strip().lower()}|{(name or '').strip().lower()}"
    if key in _CACHE:
        return _CACHE[key]
    result: float | None = None
    try:
        query = urllib.parse.urlencode({"q": f'artist:"{artist}" track:"{name}"', "limit": 1})
        search = _get(f"{BASE}/search?{query}", opener)
        rows = search.get("data") or []
        track_id = rows[0].get("id") if rows else None
        if track_id:
            detail = _get(f"{BASE}/track/{track_id}", opener)
            bpm = float(detail.get("bpm") or 0)
            result = bpm if bpm > 0 else None
    except Exception:  # noqa: BLE001 — 网络/解析任何问题都不影响律动
        result = None
    _CACHE[key] = result
    return result


def clear_cache() -> None:
    _CACHE.clear()
