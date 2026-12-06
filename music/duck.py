"""music/duck.py — 开口降音/暂停：单次快照、2s 冷却、可靠恢复。

只在「尚未降音」时记录原始音量；内部音量修改不调用 control_mark；
只有显式播放控制才算“用户改状态”，本轮结束才不覆盖。
"""

from __future__ import annotations

import time

from config import config
from music import player_api
from music.metadata import request_refresh
from music.spotify import SpotifyError

COOLDOWN_SEC = 2.0
MIN_VOLUME = 5
STALE_SEC = 30.0
_DUCKED = False
_SAVED_VOLUME: int | None = None
_PAUSED = False
_CONTROLLED = False
_DUCKED_AT = 0.0


def ducked() -> bool:
    return _DUCKED


def control_mark() -> None:
    """显式播放控制（切歌/暂停/搜歌/调音量）后调用。"""
    global _CONTROLLED
    _CONTROLLED = True


def reset() -> None:
    global _DUCKED, _SAVED_VOLUME, _PAUSED, _CONTROLLED, _DUCKED_AT
    _DUCKED, _SAVED_VOLUME, _PAUSED, _CONTROLLED, _DUCKED_AT = False, None, False, False, 0.0


def snapshot() -> dict:
    return {"ducked": _DUCKED, "saved_volume": _SAVED_VOLUME, "paused": _PAUSED,
            "controlled": _CONTROLLED, "ducked_at": _DUCKED_AT}


def _apply_volume(percent: int) -> str:
    """低层音量设置：不标记 controlled、不覆盖 saved_volume。"""
    percent = max(1, min(100, int(percent)))
    api = player_api.api()
    try:
        ok = (player_api.set_volume(api, percent) in (200, 202, 204)) if api else \
            player_api.applescript_volume(percent)
    except (SpotifyError, PermissionError):
        ok = False
    if ok:
        request_refresh()
        return f"音量已设为 {percent}%。"
    return "调整音量失败：Spotify 暂时不可用。"


def _pause() -> bool:
    api = player_api.api()
    try:
        return (player_api.pause(api) in (200, 202, 204)) if api else player_api.applescript("pause")
    except (SpotifyError, PermissionError):
        return False


def _resume() -> bool:
    api = player_api.api()
    try:
        return (player_api.resume(api) in (200, 202, 204)) if api else player_api.applescript("play")
    except (SpotifyError, PermissionError):
        return False


def duck_on_speech() -> str:
    """用户开口：首次有效开口降音/暂停，冷却与已降音期间不重复。"""
    global _DUCKED, _SAVED_VOLUME, _PAUSED, _CONTROLLED, _DUCKED_AT
    if not config.music_duck_on_speech:
        return ""
    now = time.monotonic()
    if _DUCKED or now - _DUCKED_AT < COOLDOWN_SEC:
        return ""
    now_play = player_api.now_playing(player_api.api())
    if not now_play or not now_play.get("playing"):
        return ""
    volume = now_play.get("volume")
    if volume is None or int(volume) <= MIN_VOLUME:
        return ""
    _SAVED_VOLUME, _DUCKED, _PAUSED, _CONTROLLED, _DUCKED_AT = int(volume), True, False, False, now
    if config.music_speech_action == "pause":
        _PAUSED = _pause()
        return "已暂停音乐。" if _PAUSED else "暂停失败：没有可用的 Spotify 控制通道。"
    return _apply_volume(max(1, round(int(volume) * config.music_duck_ratio)))


def restore_after_turn() -> str:
    """本轮结束：未被显式控制覆盖时恢复到最初音量/播放状态。"""
    global _CONTROLLED
    if not _DUCKED:
        return ""
    saved, paused, controlled = _SAVED_VOLUME, _PAUSED, _CONTROLLED
    reset()
    if controlled:
        return ""
    if paused:
        return "已恢复播放。" if _resume() else "恢复播放失败。"
    if saved is not None:
        message = _apply_volume(int(saved))
        _CONTROLLED = False
        return message
    return ""


def restore_if_stale(now: float | None = None) -> str:
    """看门狗：纯噪声触发降音且没有有效轮次时兜底恢复。"""
    stamp = time.monotonic() if now is None else now
    if _DUCKED and stamp - _DUCKED_AT > STALE_SEC:
        return restore_after_turn()
    return ""
