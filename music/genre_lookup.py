"""music/genre_lookup.py — MusicBrainz 免费流派补全（stdlib，仅后台线程用）。

Spotify 有时不返回 artist.genres（如 AC/DC），这里按 artist+track 查一次公开
标签库：3s 超时、≥1.1s 限流、按 artist|track 内存缓存，空结果同样缓存避免重复。
"""

from __future__ import annotations

import json
import threading
import time
import urllib.parse
import urllib.request

BASE = "https://musicbrainz.org/ws/2/recording/"
USER_AGENT = "ReachyMini/1.0 (https://github.com/pollen-robotics/reachy_mini)"
TIMEOUT = 3.0
MIN_INTERVAL = 1.1  # MusicBrainz 要求 ≤1 req/s
_CACHE: dict[str, tuple[str, ...]] = {}
_lock = threading.Lock()
_last_call = 0.0


def _throttle() -> None:
    global _last_call
    wait = MIN_INTERVAL - (time.monotonic() - _last_call)
    if wait > 0:
        time.sleep(wait)
    _last_call = time.monotonic()


def lookup(artist: str, name: str, *, opener=urllib.request.urlopen) -> tuple[str, ...]:
    key = f"{(artist or '').strip().lower()}|{(name or '').strip().lower()}"
    if not artist or not name:
        return ()
    if key in _CACHE:
        return _CACHE[key]
    tags: list[str] = []
    try:
        query = urllib.parse.urlencode({
            "query": f'artist:"{artist}" AND recording:"{name}"',
            "fmt": "json", "limit": 5,
        })
        with _lock:
            _throttle()
            request = urllib.request.Request(f"{BASE}?{query}",
                                             headers={"User-Agent": USER_AGENT})
            with opener(request, timeout=TIMEOUT) as response:
                payload = json.loads(response.read().decode() or "{}")
        for recording in payload.get("recordings") or []:
            for tag in recording.get("tags") or []:
                value = str(tag.get("name") or "").strip()
                if value and value not in tags:
                    tags.append(value)
    except Exception:  # noqa: BLE001 — 网络/解析失败一律回退空标签
        tags = []
    result = tuple(tags)
    _CACHE[key] = result
    return result


def clear_cache() -> None:
    _CACHE.clear()
