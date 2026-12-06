"""music/metadata.py — 播放器元数据：后台轮询 + 无锁快照（主线程只读）。

双源：Spotify Web API（配了 client_id 才启用）与 AppleScript（本机 Spotify /
Apple Music，零配置）。任何网络/osascript 都只在 worker 线程执行。
"""

from __future__ import annotations

import subprocess
import threading
import time
from dataclasses import dataclass

from config import config

RETRY_BACKOFF = 60.0
_PLAYERS = ("Spotify", "Music")


@dataclass(frozen=True)
class Playback:
    name: str
    artist: str
    album: str
    is_playing: bool
    track_id: str = ""
    artist_id: str = ""
    genres: tuple[str, ...] = ()


_SCRIPT = """
if application "{player}" is not running then return ""
tell application "{player}"
  try
    set state_text to (player state as text)
  on error
    return ""
  end try
  try
    set track_name to (name of current track) as text
  on error
    return ""
  end try
  set track_artist to ""
  set track_album to ""
  try
    set track_artist to (artist of current track) as text
  end try
  try
    set track_album to (album of current track) as text
  end try
  return state_text & "|" & track_name & "|" & track_artist & "|" & track_album
end tell
"""


def parse_applescript(output: str) -> Playback | None:
    """解析 `state|name|artist|album`（字段可含 `|`，以首尾为准）。"""
    text = (output or "").strip()
    if not text or text.count("|") < 3:
        return None
    state, rest = text.split("|", 1)
    if state == "stopped":
        state = "paused"
    if state not in ("playing", "paused"):
        return None
    parts = rest.split("|")
    if len(parts) < 3:
        return None
    name, artist, album = parts[0], parts[1], "|".join(parts[2:])
    if not name.strip():
        return None
    return Playback(name=name.strip(), artist=artist.strip(), album=album.strip(),
                    is_playing=state == "playing")


class AppleScriptSource:
    def __init__(self) -> None:
        self._seen: set[str] = set()  # 同类失败只打一次

    def poll(self) -> Playback | None:
        for player in _PLAYERS:
            try:
                proc = subprocess.run(
                    ["osascript", "-e", _SCRIPT.format(player=player)],
                    capture_output=True, text=True, timeout=3.0, check=False,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                self._report(f"{player}: {type(exc).__name__}: {exc}")
                continue
            if proc.returncode != 0:
                reason = (proc.stderr or "").strip().splitlines()
                self._report(f"{player}: exit {proc.returncode} {reason[-1] if reason else ''}")
                continue
            playback = parse_applescript(proc.stdout)
            if playback is not None:
                return playback
            if proc.stdout.strip():
                self._report(f"{player}: 无法解析 {proc.stdout.strip()[:60]!r}")
        return None

    def _report(self, reason: str) -> None:
        if reason not in self._seen:  # 同类只打一次，不静默吞错
            self._seen.add(reason)
            print(f"[META] AppleScript 失败：{reason}", flush=True)


class SpotifySource:
    def __init__(self, api) -> None:
        self.api = api
        self._warned = False

    def poll(self) -> Playback | None:
        try:
            raw = self.api.currently_playing()
        except Exception as exc:  # 未授权/刷新失败都降级 AppleScript
            if not self._warned:
                self._warned = True
                detail = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
                print(f"[META] Spotify Web API 未授权（请先运行 python -m music.spotify），"
                      f"已降级 AppleScript：{detail}", flush=True)
            raise
        if raw is None:
            return None
        genres = self.api.artist_genres(raw.get("artist_id", ""))
        return Playback(name=raw["name"], artist=raw["artist"], album=raw["album"],
                        is_playing=raw["is_playing"], track_id=raw["track_id"],
                        artist_id=raw.get("artist_id", ""), genres=tuple(genres))


class FailoverSource:
    """web 失败（含 429/网络）→ 退避 60s，期间走 AppleScript。"""

    def __init__(self, web=None, apple=None) -> None:
        self.web, self.apple = web, apple
        self._retry_at = 0.0

    def poll(self) -> Playback | None:
        now = time.monotonic()
        if self.web is not None and now >= self._retry_at:
            try:
                return self.web.poll()
            except Exception:  # noqa: BLE001 — 任何失败都退避并降级
                self._retry_at = now + RETRY_BACKOFF
        if self.apple is not None:
            return self.apple.poll()
        return None


def build_source(mode: str | None = None, api=None) -> FailoverSource | None:
    mode = (mode or config.music_meta_source).strip().lower()
    if mode == "off":
        return None
    apple = AppleScriptSource() if mode in ("auto", "applescript") else None
    web = SpotifySource(api) if api is not None and mode in ("auto", "web") else None
    if mode == "web":
        apple = None
    if web is None and apple is None:
        return None
    return FailoverSource(web, apple)


class PlaybackWorker:
    """daemon 线程只投影快照；主线程每 tick 读 `snapshot()`，不加锁做 I/O。"""

    def __init__(self, source, poll_sec: float | None = None) -> None:
        self.source = source
        self.poll_sec = max(0.5, poll_sec or config.metadata_poll_sec)
        self._snapshot: Playback | None = None
        self._started = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self.source is None or self._thread is not None:
            return
        kind = "spotify+applescript" if getattr(self.source, "web", None) else "applescript"
        print(f"[META] 元数据轮询已启动 source={kind} 间隔={self.poll_sec:.1f}s", flush=True)
        self._started = True
        self._thread = threading.Thread(target=self._run, name="metadata", daemon=True)
        self._thread.start()

    def snapshot(self) -> Playback | None:
        return self._snapshot

    def _run(self) -> None:
        while not self._stop.is_set():
            if self._stop.wait(self.poll_sec):  # 先等一个周期：启动期不抢 I/O
                return
            try:
                self._snapshot = self.source.poll()
            except Exception:  # noqa: BLE001 — worker 不因单次失败退出
                self._snapshot = self._snapshot
            self._stop.wait(self.poll_sec)

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
