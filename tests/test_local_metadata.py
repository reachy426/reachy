"""Local metadata adapters, using their real wire/file formats without launching players."""
import json
import os
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import pytest

from music import local_metadata as local
from music.applescript import COG_SCRIPT, AppleScriptSource
from music.metadata import FailoverSource, Playback, build_source


def test_cog_duration_and_progress_use_seconds():
    row = "playing|曲名|歌手|专辑|45\nREACHY-TIME|12,5|180,25"
    with patch("music.applescript.subprocess.run", return_value=subprocess.CompletedProcess([], 0, row)) as run:
        playback = AppleScriptSource(("Cog",)).poll()
    assert playback is not None
    assert playback.device_type == "Cog"
    assert (playback.name, playback.artist, playback.album, playback.volume) == ("曲名", "歌手", "专辑", 45)
    assert (playback.progress_ms, playback.duration_ms) == (12_500, 180_250)
    assert run.call_args.args[0] == ["osascript", "-e", COG_SCRIPT]


@pytest.mark.skipif(not Path("/Applications/Cog.app").is_dir(), reason="Cog scripting dictionary not installed")
def test_cog_script_compiles(tmp_path):
    result = subprocess.run(["osacompile", "-o", str(tmp_path / "cog.scpt"), "-e", COG_SCRIPT],
                            capture_output=True, text=True, timeout=8, check=False)
    assert result.returncode == 0, result.stderr


def test_foobar_export_lifecycle(tmp_path):
    path = tmp_path / "foobar2000_nowplaying.txt"
    started = time.time() - 10
    path.write_text("true|Song|Artist|Album|12.34|180.25", encoding="utf-8")
    playback = local._foobar(path, started)
    assert playback is not None and playback.is_playing
    assert (playback.name, playback.progress_ms, playback.duration_ms) == ("Song", 12_340, 180_250)
    assert local._foobar(path, time.time() + 1) is None  # Leftover cache from a previous launch.
    os.utime(path, (started + 1, started + 1))
    assert local._foobar(path, started) is None  # An active player writes progress every second.
    path.write_text("false|Next|Artist||33.8|240", encoding="utf-8")
    playback = local._foobar(path, started)
    assert playback is not None and not playback.is_playing and playback.name == "Next"
    path.write_text("false|Nothing Playing|||0|1", encoding="utf-8")
    assert local._foobar(path, started) is None


def test_netease_requires_running_companion_and_matching_snapshot(tmp_path):
    path = tmp_path / "nowplaying.json"
    payload = {"title": "夜曲", "artist": "周杰伦", "album": "十一月的萧邦", "isPlaying": True}
    apps = {local.NETEASE: time.time() - 10}
    source = local.LocalPlayerSource()
    with patch.object(local, "NETEASE_EXPORT", path), patch.object(local, "_running_apps", return_value=apps):
        path.write_text(json.dumps(dict(payload, sourceBundleID=local.NETEASE)), encoding="utf-8")
        assert source.poll() is None  # Widget closed, even if an export exists.
        apps[local.WIDGET] = time.time() + 1
        assert source.poll() is None  # Widget restarted, but snapshot has not been rewritten.
        apps[local.WIDGET] = time.time() - 1
        playback = source.poll()
        assert playback is not None and playback.is_playing
        assert (playback.name, playback.artist, playback.duration_ms) == ("夜曲", "周杰伦", 0)
        path.write_text(json.dumps(dict(payload, sourceBundleID=local.NETEASE, isPlaying=False)), encoding="utf-8")
        playback = source.poll()
        assert playback is not None and not playback.is_playing
        path.write_text(json.dumps(dict(payload, sourceBundleID="com.apple.Music")), encoding="utf-8")
        assert source.poll() is None
        path.write_bytes(b'{"sourceBundleID":')
        assert source.poll() is None


def test_iina_ipc_reads_only_expected_properties_and_ignores_events():
    props = {"metadata": {"TITLE": "Track|曲名", "ARTIST": "Artist", "ALBUM": "Album"}, "pause": True,
             "time-pos": 31.5, "duration": 200.25, "volume": 62, "idle-active": False}

    def serve(listener):
        peer, _ = listener.accept()
        with peer, peer.makefile("rb") as reader:
            peer.settimeout(2)
            replies = []
            for _ in local.IINA_PROPERTIES:
                request = json.loads(reader.readline())
                command, key = request["command"]
                assert command == "get_property"
                assert key in local.IINA_PROPERTIES
                replies.append({"request_id": request["request_id"], "data": props.get(key), "error": "success"})
            data = "\n".join(json.dumps(row) for row in [{"event": "pause"}, *reversed(replies)]).encode() + b"\n"
            peer.sendall(data[:80])
            peer.sendall(data[80:])

    # macOS caps Unix socket addresses at 104 bytes; default pytest paths can exceed that.
    with TemporaryDirectory(dir="/tmp", prefix="reachy-iina-") as directory, \
            socket.socket(socket.AF_UNIX) as listener, ThreadPoolExecutor(1) as pool:
        path = Path(directory) / "ipc"
        listener.bind(str(path))
        listener.listen()
        listener.settimeout(2)
        worker = pool.submit(serve, listener)
        playback = local._iina(path)
        worker.result(timeout=3)
    assert playback is not None and not playback.is_playing
    assert (playback.name, playback.artist, playback.album) == ("Track|曲名", "Artist", "Album")
    assert (playback.progress_ms, playback.duration_ms, playback.volume) == (31_500, 200_250, 62)


def test_iina_missing_idle_and_untagged_media(tmp_path):
    path = tmp_path / "ipc"
    assert local._iina(path) is None
    with patch.object(local, "_iina_properties", return_value={"pause": False, "idle-active": True}):
        assert local._iina(path) is None
    with patch.object(local, "_iina_properties", return_value={"pause": False, "idle-active": False,
                                                              "media-title": "Local file.flac"}):
        playback = local._iina(path)
    assert playback is not None and playback.is_playing and playback.name == "Local file.flac"


def test_local_playing_wins_but_paused_local_does_not_mask_playing_spotify():
    playing = Playback("Local", "", "", True)
    remote = Playback("Spotify", "", "", True)
    local_source, web_source = Mock(), Mock()
    sources = FailoverSource(web=web_source, local=local_source)
    local_source.poll.return_value = playing
    assert sources.poll() == playing
    web_source.poll.assert_not_called()
    local_source.poll.return_value = Playback("Paused", "", "", False)
    web_source.poll.return_value = remote
    assert sources.poll() == remote


def test_metadata_modes():
    automatic = build_source("auto")
    apple = build_source("applescript")
    web = build_source("web", api=Mock())
    assert automatic is not None and isinstance(automatic.local, local.LocalPlayerSource)
    assert apple is not None and apple.local is None and apple.apple is not None
    assert "Cog" in apple.apple.players
    assert web is not None and web.local is None and web.apple is None
    assert build_source("off") is None
