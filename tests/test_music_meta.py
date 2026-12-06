"""元数据链路：AppleScript 解析、Failover 退避、403 跳过、Worker 不阻塞。"""
import contextlib
import io
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from music.applescript import SCRIPT, AppleScriptSource, parse_applescript
from music.metadata import FailoverSource, Playback, PlaybackWorker, SpotifySource
from music.spotify import RetryAfter, SpotifyWebApi


class AppleScriptParseTest(unittest.TestCase):
    def test_playing_paused_and_invalid(self):
        playing = parse_applescript("playing|晴天|周杰伦|叶惠美|")
        assert playing is not None
        self.assertEqual((playing.name, playing.artist, playing.album, playing.is_playing),
                         ("晴天", "周杰伦", "叶惠美", True))
        self.assertIsNone(playing.volume)
        paused = parse_applescript("paused|Song|Artist|Album|")
        assert paused is not None
        self.assertFalse(paused.is_playing)
        stopped = parse_applescript("stopped|Song|Artist|Album|")
        assert stopped is not None
        self.assertFalse(stopped.is_playing)  # stopped 视为暂停，不丢曲目
        self.assertIsNone(parse_applescript(""))
        self.assertIsNone(parse_applescript("playing|Song"))
        self.assertIsNone(parse_applescript("playing||Band|Album|"))

    def test_album_with_pipe_and_missing_name(self):
        playback = parse_applescript("playing|Track|Band|Album|Deluxe|64")
        assert playback is not None
        self.assertEqual((playback.album, playback.volume), ("Album|Deluxe", 64))



@unittest.skipUnless(shutil.which("osacompile"), "需要 macOS osacompile")
class AppleScriptSyntaxTest(unittest.TestCase):
    def test_generated_script_compiles_for_both_players(self):
        for player in ("Spotify", "Music"):
            with self.subTest(player=player), tempfile.TemporaryDirectory() as tmp:
                source = __import__("pathlib").Path(tmp) / "probe.applescript"
                source.write_text(SCRIPT.format(player=player), encoding="utf-8")
                proc = subprocess.run(["osacompile", "-o", str(source.with_suffix(".scpt")), str(source)],
                                      capture_output=True, text=True, check=False)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertNotIn("-2741", proc.stderr)


class SpotifyAuthHintTest(unittest.TestCase):
    def test_missing_token_warns_once_then_falls_back(self):
        class Api:
            def __init__(self):
                self.calls = 0

            def currently_playing(self):
                self.calls += 1
                raise RuntimeError("缺少 refresh_token，请先 --spotify-login")

        api = Api()
        source = SpotifySource(api)
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            for _ in range(3):
                with self.assertRaises(RuntimeError):
                    source.poll()
        text = buffer.getvalue()
        self.assertEqual(text.count("[META] Spotify Web API 未授权"), 1)
        self.assertIn("python -m music.spotify", text)
        self.assertIn("AppleScript", text)
        self.assertEqual(api.calls, 3)


class AppleScriptFailureTest(unittest.TestCase):
    def test_nonzero_exit_logs_once(self):
        source = AppleScriptSource()
        proc = subprocess.CompletedProcess([], 1, "", "not authorized")
        buffer = io.StringIO()
        with mock.patch("music.applescript.subprocess.run", return_value=proc), \
                contextlib.redirect_stdout(buffer):
            self.assertIsNone(source.poll())
            self.assertIsNone(source.poll())
        text = buffer.getvalue()
        self.assertEqual(text.count("AppleScript 失败：Spotify"), 1)  # 同类只打一次
        self.assertEqual(text.count("AppleScript 失败：Music"), 1)
        self.assertIn("exit 1", text)

    def test_success_returns_playback_and_clears_failure(self):
        source = AppleScriptSource()
        proc = subprocess.CompletedProcess([], 0, "playing|Song|Artist|Album|", "")
        with mock.patch("music.applescript.subprocess.run", return_value=proc):
            playback = source.poll()
        assert playback is not None
        self.assertEqual((playback.name, playback.is_playing), ("Song", True))


class SpotifyConnectedLogTest(unittest.TestCase):
    def test_connected_line_printed_once_with_volume(self):
        raw = {"is_playing": True, "volume": 42, "name": "Song", "artist": "Artist",
               "album": "Album", "track_id": "t1", "kind": "track"}
        api = mock.Mock()
        api.currently_playing.return_value = raw
        api.artist_genres.return_value = ["funk"]
        from music.metadata import SpotifySource

        source = SpotifySource(api)
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            source.poll()
            source.poll()
        text = buffer.getvalue()
        self.assertEqual(text.count("[META] Spotify Web API 已连接"), 1)
        self.assertIn("vol=42%", text)


class _Web:
    def __init__(self, fail=True):
        self.fail = fail
        self.calls = 0

    def poll(self):
        self.calls += 1
        if self.fail:
            raise TimeoutError("web down")
        return Playback("A", "B", "C", True)


class _Apple:
    def __init__(self):
        self.calls = 0

    def poll(self):
        self.calls += 1
        return Playback("Local", "Artist", "Album", True)


class FailoverTest(unittest.TestCase):
    def test_web_failure_backs_off_and_falls_back(self):
        web, apple = _Web(fail=True), _Apple()
        source = FailoverSource(web, apple)
        first = source.poll()
        assert first is not None
        self.assertEqual(first.name, "Local")
        self.assertEqual(web.calls, 1)
        second = source.poll()
        assert second is not None
        self.assertEqual(second.name, "Local")
        self.assertEqual(web.calls, 1)  # 60s 内不再打 web
        self.assertEqual(apple.calls, 2)

    def test_web_success_skips_applescript(self):
        source = FailoverSource(_Web(fail=False), _Apple())
        result = source.poll()
        assert result is not None
        self.assertEqual(result.name, "A")


class _SlowSource:
    def poll(self):
        time.sleep(0.6)
        return Playback("Slow", "A", "B", True)


class WorkerTest(unittest.TestCase):
    def test_snapshot_never_blocks_on_poll(self):
        worker = PlaybackWorker(_SlowSource(), poll_sec=0.05)
        worker.start()
        started = time.monotonic()
        self.assertIsNone(worker.snapshot())
        self.assertLess(time.monotonic() - started, 0.2)  # 主线程不等 I/O
        time.sleep(1.6)  # poll_sec 最小 0.5s + 0.6s 慢查询
        snapshot = worker.snapshot()
        assert snapshot is not None
        self.assertEqual(snapshot.name, "Slow")
        started = time.monotonic()
        worker.stop()
        self.assertLess(time.monotonic() - started, 2.5)
        self.assertFalse(worker._thread and worker._thread.is_alive())


class _ArtistApi(SpotifyWebApi):
    def __init__(self):
        super().__init__("client")
        self.calls = 0

    def _get(self, path, params=None, *, allow_401=True):
        self.calls += 1
        raise PermissionError(path)


class Spotify403Test(unittest.TestCase):
    def test_403_caches_and_skips_artist_permanently(self):
        api = _ArtistApi()
        self.assertEqual(api.artist_genres("artist-1"), [])
        self.assertIn("artist-1", api.genres_403)
        self.assertEqual(api.artist_genres("artist-1"), [])
        self.assertEqual(api.calls, 1)  # 第二次直接跳过

    def test_retry_after_carries_delay(self):
        error = RetryAfter(7.0)
        self.assertAlmostEqual(error.seconds, 7.0)


class AppleScriptSourceTest(unittest.TestCase):
    def test_source_is_constructible_offline(self):
        self.assertIsNotNone(AppleScriptSource())


if __name__ == "__main__":
    unittest.main()
