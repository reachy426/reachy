"""music/applescript.py — 本机 Spotify / Apple Music / Cog 元数据（osascript）。

元数据字段逐个读取；曲名必需，其他字段失败不丢整首曲目。
"""

from __future__ import annotations

import subprocess
import time
from dataclasses import replace

PLAYERS = ("Spotify", "Music")
COG_BUNDLE = "org.cogx.cog"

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
  set position_text to ""
  set duration_text to ""
  try
    set position_text to (player position as text)
    set duration_text to (duration of current track as text)
  end try
  return state_text & "|" & track_name & "|" & track_artist & "|" & track_album & "|" & volume_text ¬
    & linefeed & "REACHY-TIME|" & position_text & "|" & duration_text
end tell
"""

SPOTIFY_SCRIPT = SCRIPT.replace('  return state_text', '''  set artwork_text to ""
  try
    set artwork_text to (artwork url of current track) as text
  end try
  return state_text''').replace('& duration_text', '& duration_text & linefeed & "REACHY-ART|" & artwork_text')

COG_SCRIPT = (SCRIPT.replace('application "{player}"', f'application id "{COG_BUNDLE}"')
              .replace("name of current track", "title of currentEntry")
              .replace("duration of current track", "length of currentEntry")
              .replace("of current track", "of currentEntry"))


def parse_applescript(output: str, player: str = "Music"):
    """Parse the metadata row and optional player timing suffix."""
    payload, _, artwork = (output or "").partition("\nREACHY-ART|")
    text, _, timing = payload.partition("\nREACHY-TIME|")
    text = text.strip()
    progress_ms = duration_ms = 0
    if timing:
        try:
            position, duration = timing.strip().replace(",", ".").split("|")
            progress_ms = max(0, round(float(position) * 1000))
            duration_ms = max(0, round(float(duration) * (1 if player == "Spotify" else 1000)))
        except (ValueError, OverflowError):
            pass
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
                    is_playing=state == "playing", volume=volume,
                    progress_ms=progress_ms, duration_ms=duration_ms, sampled_at=time.monotonic(),
                    artwork_url=artwork.strip() if player == "Spotify" else "")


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
    def __init__(self, players: tuple[str, ...] = PLAYERS) -> None:
        self.players = players
        self._seen: set[str] = set()

    def poll(self):
        paused = None
        for player in self.players:
            script = COG_SCRIPT if player == "Cog" else (SPOTIFY_SCRIPT if player == "Spotify" else SCRIPT).format(player=player)
            try:
                proc = subprocess.run(
                    ["osascript", "-e", script],
                    capture_output=True, text=True, timeout=3.0, check=False,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                self._report(f"{player}: {type(exc).__name__}: {exc}")
                continue
            if proc.returncode != 0:
                reason = (proc.stderr or "").strip().splitlines()
                self._report(f"{player}: exit {proc.returncode} {reason[-1] if reason else ''}")
                continue
            playback = parse_applescript(proc.stdout, player)
            if playback is not None:
                playback = replace(playback, device_type=player)
                if playback.is_playing:
                    return playback
                paused = paused or playback
        return paused

    def _report(self, reason: str) -> None:
        if reason not in self._seen:
            self._seen.add(reason)
            print(f"[META] AppleScript 失败：{reason}", flush=True)
