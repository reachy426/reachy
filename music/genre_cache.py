"""music/genre_cache.py — artist_id → genres 的本地 JSON 缓存（0600 原子写）。

路径默认 ~/.reachy-mini/artist_genres_cache.json，可用 ARTIST_GENRE_CACHE 覆盖。
命中返回列表（可能是空数组，代表 Spotify 明确给过空结果），过期或没有返回 None。
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

PATH = Path(os.path.expanduser(
    os.getenv("ARTIST_GENRE_CACHE", "~/.reachy-mini/artist_genres_cache.json")))
TTL = 30 * 86400.0          # Spotify 歌单风格变化慢，30 天足够
_LOADED: dict[str, dict] | None = None


def _load() -> dict[str, dict]:
    global _LOADED
    if _LOADED is None:
        try:
            raw = json.loads(PATH.read_text())
            _LOADED = {str(k): v for k, v in raw.items() if isinstance(v, dict)}
        except (OSError, ValueError):
            _LOADED = {}
    return _LOADED


def get(artist_id: str) -> list[str] | None:
    """命中返回 genres（可能为空列表）；未命中或过期返回 None。"""
    if not artist_id:
        return None
    row = _load().get(artist_id)
    if not row or time.time() - float(row.get("at") or 0.0) > TTL:
        return None
    return [str(g) for g in row.get("genres") or []]


def put(artist_id: str, genres) -> None:
    if not artist_id:
        return
    data = _load()
    data[artist_id] = {"genres": [str(g) for g in genres], "at": time.time()}
    try:
        PATH.parent.mkdir(parents=True, exist_ok=True)
        temp = PATH.with_suffix(".tmp")
        temp.write_text(json.dumps(data))
        os.chmod(temp, 0o600)
        temp.replace(PATH)
    except OSError:
        pass  # 缓存写失败不影响主链路


def clear() -> None:
    global _LOADED
    _LOADED = None
