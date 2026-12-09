"""music/metadata.py — 播放器元数据：后台轮询 + 无锁快照（主线程只读）。

自动模式优先查询本机播放器，回退 Spotify Web API / AppleScript。所有 I/O 在 worker 线程。
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, replace

from config import config
from motion.drum_profiles import profile_for
from music.applescript import PLAYERS, AppleScriptSource
from music.artist_genres import resolve as resolve_genres
from music.local_metadata import LocalPlayerSource

RETRY_BACKOFF = 15.0  # 网络/握手超时的短退避（失败即降级 AppleScript）
_REFRESH = threading.Event()

def request_refresh() -> None:
    """播放控制后立即唤醒 worker 刷新一次（跨线程安全）。"""
    _REFRESH.set()


@dataclass(frozen=True)
class Playback:
    name: str
    artist: str
    album: str
    is_playing: bool
    track_id: str = ""
    artist_id: str = ""
    artists: tuple[tuple[str, str], ...] = ()   # ((id, name), ...) 全部合作艺人
    genres: tuple[str, ...] = ()
    genre_src: str = ""                         # spotify_artist/search/cache/lookup
    kind: str = "track"          # track / episode / ad
    volume: int | None = None    # 0–100，未知为 None
    progress_ms: int = 0
    duration_ms: int = 0
    device_type: str = ""
    prior_bpm: float | None = None  # Deezer 静态 BPM 先验（仅曲目）
    sampled_at: float = 0.0      # monotonic time at which progress_ms was sampled
    artwork_url: str = ""


class SpotifySource:
    def __init__(self, api) -> None:
        self.api = api
        self._warned = False
        self._connected = False

    def poll(self) -> Playback | None:
        try:
            raw = self.api.currently_playing()
            sampled_at = time.monotonic()
        except Exception as exc:  # 未授权/刷新失败都降级 AppleScript
            if not self._warned:
                self._warned = True
                detail = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
                print(f"[META] Spotify Web API 未授权（请先运行 python -m music.spotify），"
                      f"已降级 AppleScript：{detail}", flush=True)
            raise
        if raw is None:
            return None
        if not self._connected:
            self._connected = True
            print(f"[META] Spotify Web API 已连接：{raw.get('name') or '-'} "
                  f"({'playing' if raw.get('is_playing') else 'paused'}, "
                  f"vol={raw.get('volume') if raw.get('volume') is not None else '?'}%)", flush=True)
        pairs: list[tuple[str, str]] = list(raw.get("artists") or ())
        if not pairs and raw.get("artist"):
            pairs = [(str(raw.get("artist_id") or ""), str(raw["artist"]))]
        genres, src = resolve_genres(pairs, self.api, raw.get("name", ""))
        return Playback(name=raw["name"], artist=raw["artist"], album=raw["album"],
                        is_playing=raw["is_playing"], track_id=raw["track_id"],
                        artist_id=raw.get("artist_id", ""), artists=tuple(pairs),
                        genres=tuple(genres), genre_src=src,
                        kind=raw.get("kind", "track"), volume=raw.get("volume"),
                        progress_ms=int(raw.get("progress_ms") or 0),
                        duration_ms=int(raw.get("duration_ms") or 0),
                        device_type=raw.get("device_type", ""), sampled_at=sampled_at, artwork_url=raw.get("artwork_url", ""))


class FailoverSource:
    def __init__(self, web=None, apple=None, local=None) -> None:
        self.web, self.apple, self.local = web, apple, local
        self._retry_at = 0.0

    def poll(self) -> Playback | None:
        local = self.local.poll() if self.local is not None else None
        if local is not None and local.is_playing:
            return local
        now, web = time.monotonic(), None
        if self.web is not None and now >= self._retry_at:
            try:
                web = self.web.poll()
            except Exception:  # noqa: BLE001 — 任何失败都退避并降级
                self._retry_at = now + RETRY_BACKOFF
        if web is not None and web.is_playing:
            return web
        apple = self.apple.poll() if self.apple is not None else None
        return apple if apple is not None and apple.is_playing else (local or apple or web)


def build_source(mode: str | None = None, api=None) -> FailoverSource | None:
    mode = (mode or config.music_meta_source).strip().lower()
    players = ("Cog", *PLAYERS) if mode == "applescript" else PLAYERS
    apple = AppleScriptSource(players) if mode in ("auto", "applescript") else None
    web = SpotifySource(api) if api is not None and mode in ("auto", "web") else None
    local = LocalPlayerSource() if mode == "auto" else None
    return FailoverSource(web, apple, local) if web or apple or local else None


def _attach_genres(playback: Playback, lookup) -> tuple[Playback, str]:
    """genres 为空时后台补全一次；返回 (playback, 来源)。"""
    if playback.genres or playback.kind != "track" or not playback.is_playing:
        return playback, playback.genre_src or "spotify"
    tags = lookup(playback.artist, playback.name) if lookup is not None else ()
    if tags:
        return replace(playback, genres=tuple(tags)), "lookup"
    return playback, "dsp"


def _attach_prior(playback: Playback | None, lookup) -> Playback | None:
    if playback is None or not playback.is_playing or lookup is None:
        return playback
    if playback.kind != "track" or not playback.name:
        return playback
    bpm = lookup(playback.artist, playback.name)
    if bpm and bpm > 0:
        return replace(playback, prior_bpm=float(bpm))
    return playback


class PlaybackWorker:
    """daemon 线程只投影快照；主线程每 tick 读 `snapshot()`，不加锁做 I/O。"""

    def __init__(self, source, poll_sec: float | None = None, lookup=None,
                 interval_fn=None, genre_lookup=None) -> None:
        self.source = source
        self.interval_fn = interval_fn
        self.lookup = lookup
        self.genre_lookup = genre_lookup
        self._genre_logged = ""
        self.poll_sec = max(0.5, poll_sec or config.metadata_poll_sec)
        self._snapshot: Playback | None = None
        self._started = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self.source is None or self._thread is not None:
            return
        kind = "spotify+applescript" if getattr(self.source, "web", None) else "applescript"
        if getattr(self.source, "local", None):
            kind = f"local+{kind}"
        print(f"[META] 元数据轮询已启动 source={kind} 间隔={self.poll_sec:.1f}s", flush=True)
        self._started = True
        self._thread = threading.Thread(target=self._run, name="metadata", daemon=True)
        self._thread.start()

    def snapshot(self) -> Playback | None:
        return self._snapshot

    def _log_genre(self, playback: Playback, source_kind: str) -> None:
        from music.classifier import classify_genres

        key = playback.track_id or f"{playback.name}|{playback.artist}"
        if key == self._genre_logged:
            return
        self._genre_logged = key
        preset, _score = classify_genres(list(playback.genres))
        print(f"[GENRE] 曲目={playback.name or '-'} 歌手={playback.artist or '-'} "
              f"genres={list(playback.genres)} -> 预设={preset or '待定'} "
              f"混音模板={profile_for(preset).name} (src={source_kind})", flush=True)

    def _run(self) -> None:
        while not self._stop.is_set():
            if _REFRESH.wait(self.poll_sec):  # 控制后立即刷新，否则等一个周期
                _REFRESH.clear()
            elif self._stop.is_set():
                return
            try:
                polled = self.source.poll()
                if polled is not None:
                    polled, source_kind = _attach_genres(polled, self.genre_lookup)
                    self._log_genre(polled, source_kind)
                self._snapshot = _attach_prior(polled, self.lookup) if polled else polled
                if self.interval_fn is not None:
                    self.poll_sec = max(0.5, float(self.interval_fn(self._snapshot)))
            except Exception:  # noqa: BLE001 — worker 不因单次失败退出
                self._snapshot = self._snapshot
            self._stop.wait(self.poll_sec)

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
