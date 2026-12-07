"""music/applescript.py — 本机 Spotify / Apple Music 元数据（零配置，osascript）。

字段逐个 try：`name` 失败则放弃该播放器，`artist`/`album`/`sound volume` 失败
用空串兜底，保证永远输出 5 段，不因单字段异常丢失整首曲目。
"""

from __future__ import annotations

import subprocess
from dataclasses import replace

PLAYERS = ("Spotify", "Music")

SCRIPT = """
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
  set volume_text to ""
  try
    set track_artist to (artist of current track) as text
  end try
  try
    set track_album to (album of current track) as text
  end try
  try
    set volume_text to (sound volume as text)
  end try
  return state_text & "|" & track_name & "|" & track_artist & "|" & track_album & "|" & volume_text
end tell
"""


def parse_applescript(output: str):
    """解析 `state|name|artist|album|volume` → (state, name, artist, album, volume)。"""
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
    volume = None
    if parts[-1].strip().isdigit():  # 末段是音量
        volume = max(0, min(100, int(parts[-1].strip())))
        parts = parts[:-1]
    while len(parts) > 3 and not parts[-1].strip():
        parts.pop()  # 末段为空（老脚本/缺字段）不留尾随 "|"
    name, artist = parts[0].strip(), parts[1].strip()
    album = "|".join(parts[2:]).strip()
    if not name:
        return None
    from music.metadata import Playback

    return Playback(name=name, artist=artist, album=album,
                    is_playing=state == "playing", volume=volume)


POSITION_SCRIPT = """
if application "{player}" is not running then return ""
tell application "{player}"
  try
    if player state is not playing then return ""
    return (player position as text)
  on error
    return ""
  end try
end tell
"""


def position(timeout: float = 1.5) -> float | None:
    """当前播放位置（秒）→ 毫秒；仅用于标注瞬间校准本地插值时钟。"""
    for player in PLAYERS:
        try:
            proc = subprocess.run(
                ["osascript", "-e", POSITION_SCRIPT.format(player=player)],
                capture_output=True, text=True, timeout=timeout, check=False,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        text = (proc.stdout or "").strip()
        if proc.returncode != 0 or not text:
            continue
        try:
            return float(text.replace(",", ".")) * 1000.0
        except ValueError:
            continue
    return None


class AppleScriptSource:
    def __init__(self) -> None:
        self._seen: set[str] = set()

    def poll(self):
        for player in PLAYERS:
            try:
                proc = subprocess.run(
                    ["osascript", "-e", SCRIPT.format(player=player)],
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
                return replace(playback, device_type=player)
        return None

    def _report(self, reason: str) -> None:
        if reason not in self._seen:
            self._seen.add(reason)
            print(f"[META] AppleScript 失败：{reason}", flush=True)
