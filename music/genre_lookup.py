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

# Spotify / MusicBrainz 都空时的离线兜底：常见经典摇滚/放克/爵士/灵魂乐
ARTIST_TAGS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("creedence clearwater revival", ("classic rock", "southern rock", "rock and roll")),
    ("creedence", ("classic rock", "southern rock")),
    ("acdc", ("classic rock", "hard rock")),
    ("ac/dc", ("classic rock", "hard rock")),
    ("eric clapton", ("classic rock", "blues rock")),
    ("steely dan", ("classic rock", "jazz rock")),
    ("led zeppelin", ("classic rock", "hard rock")),
    ("pink floyd", ("classic rock", "progressive rock")),
    ("deep purple", ("classic rock", "hard rock")),
    ("black sabbath", ("classic rock", "heavy metal")),
    ("rolling stones", ("classic rock", "rock and roll")),
    ("the who", ("classic rock", "rock and roll")),
    ("the beatles", ("classic rock", "rock and roll")),
    ("lynyrd skynyrd", ("southern rock", "classic rock")),
    ("dire straits", ("classic rock", "blues rock")),
    ("jimi hendrix", ("classic rock", "psychedelic rock")),
    ("bob dylan", ("folk rock", "classic rock")),
    ("queen", ("classic rock", "arena rock")),
    ("eagles", ("classic rock", "country rock")),
    ("santana", ("latin rock", "classic rock")),
    ("doobie brothers", ("classic rock", "southern rock")),
    ("james brown", ("funk", "soul")),
    ("earth wind", ("funk", "soul")),
    ("kool & the gang", ("funk", "disco")),
    ("tower of power", ("funk", "soul")),
    ("sly and the family stone", ("funk", "soul")),
    ("curtis mayfield", ("soul", "funk")),
    ("stevie wonder", ("soul", "motown")),
    ("marvin gaye", ("soul", "motown")),
    ("aretha franklin", ("soul", "motown")),
    ("al green", ("soul", "motown")),
    ("bill withers", ("soul", "funk")),
    ("nina simone", ("soul", "jazz")),
    ("miles davis", ("jazz", "bebop")),
    ("john coltrane", ("jazz", "bebop")),
    ("dave brubeck", ("jazz", "cool jazz")),
    ("chic", ("disco", "funk")),
    ("prince", ("funk", "soul")),
)


# 关键词会撞车（funk/soul、house/latin 同分）的艺人直接给预设，避免掉进 indie
ARTIST_PRESET: tuple[tuple[str, str], ...] = (
    ("james brown", "funk"), ("earth wind", "funk"), ("kool & the gang", "funk"),
    ("tower of power", "funk"), ("sly and the family stone", "funk"),
    ("curtis mayfield", "funk"), ("chic", "funk"), ("prince", "funk"),
    ("stevie wonder", "rnb"), ("marvin gaye", "rnb"), ("aretha franklin", "rnb"),
    ("al green", "rnb"), ("bill withers", "rnb"), ("nina simone", "rnb"),
    ("miles davis", "jazz"), ("john coltrane", "jazz"), ("dave brubeck", "jazz"),
    ("steely dan", "jazz"), ("creedence", "rock"), ("acdc", "rock"), ("ac/dc", "rock"),
    ("eric clapton", "rock"), ("led zeppelin", "rock"), ("pink floyd", "rock"),
    ("deep purple", "rock"), ("black sabbath", "rock"), ("rolling stones", "rock"),
    ("the who", "rock"), ("the beatles", "rock"), ("lynyrd skynyrd", "rock"),
    ("dire straits", "rock"), ("jimi hendrix", "rock"), ("bob dylan", "folk"),
    ("queen", "rock"), ("eagles", "rock"), ("santana", "rock"),
    ("doobie brothers", "rock"),
)


def preset_for(artist: str) -> str | None:
    """已知艺人直接给预设；未知艺人返回 None，交给标签/ DSP。"""
    key = _norm(artist)
    if not key:
        return None
    return next((preset for needle, preset in ARTIST_PRESET if _norm(needle) in key), None)


def _norm(text: str) -> str:
    return " ".join("".join(c if c.isalnum() else " " for c in (text or "").lower()).split())


def fallback(artist: str) -> tuple[str, ...]:
    """按艺人名匹配离线词典；不含曲目名，避免不同版本串味。"""
    key = _norm(artist)
    if not key:
        return ()
    for needle, tags in ARTIST_TAGS:
        if _norm(needle) in key:
            return tags
    return ()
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
    if local := fallback(artist):
        _CACHE[key] = local
        return local
    tags = musicbrainz(artist, name, opener=opener)
    _CACHE[key] = tags
    return tags


def musicbrainz(artist: str, name: str, *, opener=urllib.request.urlopen) -> tuple[str, ...]:
    """只查 MusicBrainz（不含本地词典），供 Spotify 原生空结果时兜底。"""
    if not artist or not name:
        return ()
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
    return tuple(tags)


def clear_cache() -> None:
    _CACHE.clear()
