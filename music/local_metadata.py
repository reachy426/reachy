"""Read-only metadata from local macOS players, off the audio/motion loop."""
from __future__ import annotations

import json
import os
import socket
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

from music.applescript import COG_BUNDLE, AppleScriptSource

if TYPE_CHECKING:
    from music.metadata import Playback

FOOBAR = "com.foobar2000.mac"
IINA = "com.colliderli.iina"
NETEASE = "com.netease.163music"
WIDGET = "com.marigold.NowPlayingWidget"
FOOBAR_EXPORT = Path.home() / "Library/Caches/foobar2000_nowplaying.txt"
NETEASE_EXPORT = Path.home() / "Library/Application Support/NowPlayingWidget/nowplaying.json"
IINA_SOCKET = Path.home() / ".reachy-mini/iina/ipc"
MAX_BYTES = 64 * 1024
IINA_PROPERTIES = ("metadata", "media-title", "pause", "idle-active", "time-pos", "duration", "volume")
APPS_SCRIPT = f"""
ObjC.import('AppKit');
const launches = {{}};
for (const id of {json.dumps((COG_BUNDLE, FOOBAR, IINA, NETEASE, WIDGET))}) {{
    const apps = $.NSRunningApplication.runningApplicationsWithBundleIdentifier(id);
    if (Number(apps.count) > 0) {{
        launches[id] = Number(apps.firstObject.launchDate.timeIntervalSince1970) || 0;
    }}
}}
JSON.stringify(launches);
"""


def _running_apps() -> dict[str, float]:
    if sys.platform != "darwin":
        return {}
    try:
        result = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", APPS_SCRIPT],
                                capture_output=True, timeout=1.5, check=True)
        return json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}


def _read_export(path: Path, started: float) -> tuple[bytes, float]:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as file:
            info = os.fstat(file.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_mtime < started:
                return b"", 0.0
            data = file.read(MAX_BYTES + 1)
        if len(data) <= MAX_BYTES:
            return data, max(0.0, time.time() - info.st_mtime)
    except OSError:
        pass
    return b"", 0.0


def _text(value: object) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _milliseconds(seconds: object) -> int:
    if isinstance(seconds, (int, float, str)) and not isinstance(seconds, bool):
        try:
            return max(0, round(float(seconds) * 1000))
        except (ValueError, OverflowError):
            pass
    return 0


def _foobar(path: Path, started: float) -> Playback | None:
    from music.metadata import Playback

    data, age = _read_export(path, started)
    parts = data.decode(errors="replace").strip().split("|")
    if len(parts) != 6:
        return None
    state, title, artist, album, position, duration = map(_text, parts)
    if not title or state not in ("true", "false"):
        return None
    if (state == "false" and title == "Nothing Playing") or (state == "true" and age > 6):
        return None
    return Playback(title, artist, album, state == "true", device_type="foobar2000",
                    progress_ms=_milliseconds(position), duration_ms=_milliseconds(duration),
                    sampled_at=time.monotonic() - age)


def _netease(path: Path, started: float) -> Playback | None:
    from music.metadata import Playback

    data, _ = _read_export(path, started)
    try:
        row = json.loads(data)
    except ValueError:
        return None
    if not isinstance(row, dict) or row.get("sourceBundleID") != NETEASE:
        return None
    if not (title := _text(row.get("title"))) or not isinstance(playing := row.get("isPlaying"), bool):
        return None
    return Playback(title, _text(row.get("artist")), _text(row.get("album")), playing,
                    device_type="网易云音乐", sampled_at=time.monotonic())


def _iina_properties(path: Path) -> dict[str, object]:
    pending = dict(enumerate(IINA_PROPERTIES, 1))
    request = "".join(json.dumps({"command": ["get_property", prop], "request_id": i}) + "\n"
                      for i, prop in pending.items()).encode()
    result: dict[str, object] = {}
    limit = MAX_BYTES
    deadline = time.monotonic() + 0.5
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(0.5)
        connection.connect(str(path))
        connection.sendall(request)
        buffer = b""
        while pending:
            if (remaining := deadline - time.monotonic()) <= 0 or limit <= 0:
                return {}
            connection.settimeout(remaining)
            chunk = connection.recv(min(limit, 4096))
            if not chunk:
                return {}
            limit -= len(chunk)
            buffer += chunk
            while b"\n" in buffer:
                line, _, buffer = buffer.partition(b"\n")
                reply = json.loads(line)
                if isinstance(reply, dict) and type(request_id := reply.get("request_id")) is int:
                    prop = pending.pop(request_id, None)
                    if prop is not None and reply.get("error") == "success":
                        result[prop] = reply.get("data")
    return result


def _iina(path: Path) -> Playback | None:
    from music.metadata import Playback

    try:
        row = _iina_properties(path)
    except (OSError, ValueError):
        return None
    if row.get("idle-active") is not False or not isinstance(paused := row.get("pause"), bool):
        return None
    tags = row.get("metadata")
    tags = {key.lower(): value for key, value in tags.items()} if isinstance(tags, dict) else {}
    if not (title := _text(tags.get("title")) or _text(row.get("media-title"))):
        return None
    volume = row.get("volume")
    percent = min(100, _milliseconds(volume) // 1000) if isinstance(volume, (int, float)) else None
    return Playback(title, _text(tags.get("artist")), _text(tags.get("album")), not paused,
                    device_type="IINA", volume=percent, progress_ms=_milliseconds(row.get("time-pos")),
                    duration_ms=_milliseconds(row.get("duration")), sampled_at=time.monotonic())


class LocalPlayerSource:
    def __init__(self) -> None:
        self.cog = AppleScriptSource(("Cog",))

    def _poll(self, apps: dict[str, float]):
        if COG_BUNDLE in apps:
            yield self.cog.poll()
        if FOOBAR in apps:
            yield _foobar(FOOBAR_EXPORT, apps[FOOBAR])
        if IINA in apps:
            yield _iina(IINA_SOCKET)
        if NETEASE in apps and WIDGET in apps:
            yield _netease(NETEASE_EXPORT, max(apps[NETEASE], apps[WIDGET]))

    def poll(self) -> Playback | None:
        paused = None
        for playback in self._poll(_running_apps()):
            if playback is not None and playback.is_playing:
                return playback
            paused = paused or playback
        return paused
