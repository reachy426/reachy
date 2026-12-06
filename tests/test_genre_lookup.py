"""流派补全：MusicBrainz 解析/缓存、无结果回退、worker 合并与单曲日志。"""
import contextlib
import io
import json
import time
import unittest
from unittest import mock

from music import genre_lookup
from music.classifier import classify_genres
from music.metadata import Playback, PlaybackWorker


class _Response:
    def __init__(self, payload: dict):
        self._data = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def read(self):
        return self._data


class LookupTest(unittest.TestCase):
    def setUp(self):
        genre_lookup.clear_cache()
        self.enterContext(mock.patch("music.genre_lookup._throttle"))

    def test_recording_tags_parsed_and_cached(self):
        calls = []

        def opener(request, timeout=3):
            calls.append(request.full_url)
            return _Response({"recordings": [
                {"tags": [{"name": "hard rock"}, {"name": "rock"}, {"name": "hard rock"}]},
                {"tags": [{"name": "heavy metal"}]},
            ]})

        self.assertEqual(genre_lookup.lookup("Unknown Band", "Thunderstruck", opener=opener),
                         ("hard rock", "rock", "heavy metal"))
        self.assertEqual(genre_lookup.lookup("Unknown Band", "Thunderstruck", opener=opener),
                         ("hard rock", "rock", "heavy metal"))
        self.assertEqual(len(calls), 1)  # 同曲缓存
        self.assertIn("musicbrainz.org", calls[0])

    def test_empty_and_timeout_fall_back_and_cache(self):
        def empty(_request, timeout=3):
            return _Response({"recordings": []})

        self.assertEqual(genre_lookup.lookup("A", "B", opener=empty), ())

        calls = []

        def boom(request, timeout=3):
            calls.append(1)
            raise TimeoutError("slow")

        self.assertEqual(genre_lookup.lookup("C", "D", opener=boom), ())
        self.assertEqual(genre_lookup.lookup("C", "D", opener=boom), ())
        self.assertEqual(len(calls), 1)  # 失败也缓存
        self.assertEqual(genre_lookup.lookup("", "D", opener=boom), ())


class ClassifierPriorityTest(unittest.TestCase):
    def test_hard_rock_maps_to_rock_not_indie(self):
        for genres in (["hard rock"], ["classic rock"], ["heavy metal"],
                       ["hard rock", "rock"], ["punk rock", "rock"]):
            with self.subTest(genres=genres):
                self.assertEqual(classify_genres(genres)[0], "rock")

    def test_true_ambiguity_still_goes_to_dsp(self):
        self.assertIsNone(classify_genres(["house", "latin"])[0])


class _Source:
    def __init__(self, genres=()):
        self.genres = tuple(genres)
        self.calls = 0

    def poll(self):
        self.calls += 1
        return Playback("Thunderstruck", "AC/DC", "The Razors Edge", True,
                        track_id="t-acdc", genres=self.genres)


class WorkerGenreTest(unittest.TestCase):
    def test_empty_genres_backfilled_and_logged_once(self):
        lookups = []

        def fake_lookup(artist, name):
            lookups.append((artist, name))
            return ("hard rock", "rock")

        worker = PlaybackWorker(_Source(), poll_sec=0.5, genre_lookup=fake_lookup)
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            worker.start()
            self.addCleanup(worker.stop)
            deadline = time.monotonic() + 3
            while worker.snapshot() is None and time.monotonic() < deadline:
                time.sleep(0.02)
            from music.metadata import request_refresh
            request_refresh()  # 触发第二轮
            time.sleep(0.4)
        snapshot = worker.snapshot()
        assert snapshot is not None
        self.assertEqual(snapshot.genres, ("hard rock", "rock"))
        self.assertEqual(lookups, [("AC/DC", "Thunderstruck")])
        log = buffer.getvalue()
        self.assertEqual(log.count("[GENRE]"), 1)
        self.assertIn("曲目=Thunderstruck", log)
        self.assertIn("歌手=AC/DC", log)
        self.assertIn("预设=rock", log)
        self.assertIn("src=lookup", log)

    def test_existing_genres_skip_lookup(self):
        lookups = []

        def fake_lookup(*_args):
            lookups.append(1)
            return ()

        worker = PlaybackWorker(_Source(genres=("rock",)), poll_sec=0.5, genre_lookup=fake_lookup)
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            worker.start()
            self.addCleanup(worker.stop)
            deadline = time.monotonic() + 3
            while worker.snapshot() is None and time.monotonic() < deadline:
                time.sleep(0.02)
        self.assertEqual(lookups, [])
        self.assertIn("src=spotify", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
