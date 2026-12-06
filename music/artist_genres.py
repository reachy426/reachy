"""music/artist_genres.py — Spotify 原生 genres 的三级兜底（仅后台 worker 用）。

1) 本地 JSON 缓存（genre_cache）；2) Spotify Web API：GET /v1/artists?ids= 一次
合并全部合作艺人的原生 genres，404/403/空时自动走 GET /v1/search?type=artist
同源兜底；3) 仍为空才依次查 MusicBrainz 与本地高频艺人词典。
返回值第二项是日志来源：spotify_artist | spotify_search | cache | lookup。
"""

from __future__ import annotations

from music import genre_cache
from music.genre_lookup import fallback, musicbrainz


def pairs_of(playback) -> list[tuple[str, str]]:
    """当前曲目的全部艺人 (id, name)；老数据缺 artists 时退回单个艺人。"""
    pairs = [(str(i), name) for i, name in (getattr(playback, "artists", ()) or ())
             if name]
    if not pairs:
        name = str(getattr(playback, "artist", "") or "")
        pairs = [(str(getattr(playback, "artist_id", "") or ""), name)] if name else []
    return pairs


def spotify_genres(api, pairs: list[tuple[str, str]]) -> tuple[list[str], str]:
    """批量 /artists?ids= 优先；返回空则逐个 search 兜底。结果写缓存。"""
    ids = [artist_id for artist_id, _ in pairs if artist_id]
    found = api.genre_rows(ids) if ids else {}
    src = "spotify_artist"
    if not any(found.values()):
        for artist_id, name in pairs:
            found[artist_id] = api.search_genres(name, artist_id)
        src = "spotify_search"
    merged: list[str] = []
    for artist_id, _name in pairs:
        if artist_id in found:                      # 明确返回过（含空数组）才落缓存
            genre_cache.put(artist_id, found[artist_id])
        merged += found.get(artist_id) or []
    return _uniq(merged), (src if merged else "")


def resolve(pairs: list[tuple[str, str]], api=None,
            track: str = "") -> tuple[list[str], str]:
    """三级兜底：缓存 → Spotify 原生 → MusicBrainz → 本地词典。"""
    if not pairs:
        return [], ""
    merged: list[str] = []
    src = ""
    missing: list[tuple[str, str]] = []
    for artist_id, name in pairs:
        cached = genre_cache.get(artist_id)
        if cached:
            merged += cached
            src = src or "cache"
        elif cached is None:                        # 未缓存过才值得问 Spotify
            missing.append((artist_id, name))
    if missing and api is not None:
        fresh, kind = spotify_genres(api, missing)
        if fresh:
            merged += fresh
            src = kind
    if not merged:                                  # Spotify 明确给过空 → 下一级
        for artist_id, name in pairs:
            tags = musicbrainz(name, track) or fallback(name)
            if tags:
                genre_cache.put(artist_id, tags)
                merged += [str(t) for t in tags]
                src = "lookup"
                break
    return _uniq(merged), src


def _uniq(items) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        text = str(item).strip()
        key = text.lower()
        if key and key not in seen:
            seen.add(key)
            out.append(text)
    return out
