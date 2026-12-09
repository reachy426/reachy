"""Sync Home's lyric line to player position, without doing I/O in the motion loop."""
from __future__ import annotations

import asyncio
import json
import os
import re
from bisect import bisect_right
from functools import lru_cache
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

_LRC_TIME = re.compile(r"\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]")
_OFFSET = re.compile(r"^\[offset:([+-]?\d+)\]", re.MULTILINE | re.IGNORECASE)


def parse_lrc(text: str) -> tuple[tuple[int, str], ...]:
    offset = _OFFSET.search(text)
    shift = int(offset[1]) if offset else 0
    rows = {}
    for row in text.splitlines():
        tags = list(_LRC_TIME.finditer(row))
        if not tags:
            continue
        line = row[tags[-1].end():].strip()[:500]
        for tag in tags:
            stamp = (int(tag[1]) * 60 + int(tag[2])) * 1000 + int((tag[3] or "").ljust(3, "0"))
            rows[stamp + shift] = line
    return tuple(sorted(rows.items()))


def _json(url: str):
    request = Request(url, headers={"User-Agent": "Reachy Console (synchronized lyrics)"})
    with urlopen(request, timeout=5) as result:
        return json.loads(result.read(262_144))


def _lrclib(name: str, artist: str, album: str, duration_ms: int):
    query = urlencode({"track_name": name, "artist_name": artist, "album_name": album,
                       "duration": round(duration_ms / 1000)})
    data = _json(f"https://lrclib.net/api/get?{query}")
    lyrics = data.get("syncedLyrics") if isinstance(data, dict) else None
    return parse_lrc(lyrics) if isinstance(lyrics, str) else ()


def _lyrica(name: str, artist: str, _album: str, duration_ms: int):
    url = os.getenv("REACHY_LYRICA_URL", "http://127.0.0.1:9999").strip().rstrip("/")
    if not url:
        return ()
    query = urlencode({"artist": artist, "song": name, "timestamps": "true", "pass": "true",
                       "sequence": "7,4,5,3", "fast": "true"})
    response = _json(f"{url}/lyrics/?{query}")
    data = response.get("data") if isinstance(response, dict) else None
    timed = data.get("timed_lyrics") if isinstance(data, dict) else None
    if not isinstance(timed, list):
        return ()
    lines = {}
    for row in timed:
        if not isinstance(row, dict):
            continue
        start, end, text = row.get("start_time"), row.get("end_time"), row.get("text")
        if type(start) is int and 0 <= start < duration_ms and isinstance(text, str):
            lines[start] = (end if type(end) is int else None, text.strip()[:500])
    rows = []
    starts = sorted(lines)
    for i, start in enumerate(starts):
        end, text = lines[start]
        rows.append((start, text))
        next_start = starts[i + 1] if i + 1 < len(starts) else duration_ms
        if end is not None and start < end < next_start:
            rows.append((end, ""))
    return tuple(rows)


@lru_cache(maxsize=64)
def _lookup(name: str, artist: str, album: str, duration_ms: int) -> tuple[tuple[int, str], ...]:
    for provider in (_lrclib, _lyrica):
        try:
            rows = provider(name, artist, album, duration_ms)
            if any(line for _, line in rows):
                return rows
        except HTTPError as exc:
            exc.close()
        except (OSError, ValueError):
            pass
    # Do not cache transport failures as permanent misses.
    raise LookupError("No synchronized lyrics")


class StageLyrics:
    def __init__(self, emit) -> None:
        self._emit = emit
        self._track = None
        self._rows: tuple[tuple[int, str], ...] = ()
        self._shown: tuple[str, str, str | tuple[str, str, str]] = ("", "", "")
        self._pending: asyncio.Task | None = None

    def _show(self, title: str, line: str, artwork: str | tuple[str, str, str]) -> None:
        if (title, line, artwork) != self._shown:
            self._shown = (title, line, artwork)
            self._emit("music_lyrics", title=title, line=line, **({"artwork": artwork} if artwork else {}))

    def tick(self, playback, now: float, *, active: bool) -> None:
        playing = (active and playback is not None and playback.is_playing and playback.kind == "track"
                   and 0 < playback.sampled_at <= now and now - playback.sampled_at <= 12)
        title = playback.name if playing else ""
        artwork: str | tuple[str, str, str] = playback.artwork_url if playing else ""
        if playing and playback.device_type == "Music":
            artwork = (playback.name, playback.artist, playback.album)
        track = None
        if playing and playback.duration_ms > 0 and os.getenv("REACHY_OFFLINE") != "1":
            track = (playback.name, playback.artist, playback.album, playback.duration_ms)
        if track != self._track:
            self.close()
            self._track, self._rows = track, ()
            if track is not None:
                self._pending = asyncio.create_task(self._load(track))
        if not self._rows or not track:
            self._show(title, "", artwork)
            return
        position = playback.progress_ms + (now - playback.sampled_at) * 1000
        idx = bisect_right(self._rows, position, key=lambda row: row[0]) - 1
        self._show(title, self._rows[idx][1] if idx >= 0 and position < playback.duration_ms else "", artwork)

    async def _load(self, track) -> None:
        try:
            self._rows = await asyncio.to_thread(_lookup, *track)
        except LookupError:
            return  # Missing or unavailable lyrics are intentionally blank.

    def close(self) -> None:
        if self._pending is not None:
            self._pending.cancel()
            self._pending = None
