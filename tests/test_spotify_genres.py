"""Spotify 原生 genres：批量 /artists、search 兜底、持久化缓存与来源日志。"""
import json
import tempfile
import unittest
from pathlib import Path

from music import genre_cache
from music.artist_genres import resolve, spotify_genres


class _Api:
    """按需模拟 Spotify：batch 404/空、search 命中同名艺人。"""

    def __init__(self, rows=None, search=None):
        self.rows = rows if rows is not None else {}
        self.search = search or {}
        self.calls = []

    def genre_rows(self, artist_ids):
        self.calls.append(("artists", tuple(artist_ids)))
        return self.rows

    def search_genres(self, name, artist_id=""):
        self.calls.append(("search", name))
        return self.search.get(name, [])


class _Playback:
    def __init__(self, pairs, artist="Artist", name="Song"):
        self.artists = tuple(pairs)
        self.artist = artist
        self.artist_id = pairs[0][0] if pairs else ""
        self.name = name


class GenreCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "artist_genres_cache.json"
        genre_cache.PATH, genre_cache._LOADED = self.path, None

    def tearDown(self):
        genre_cache.PATH = Path("~/.reachy-mini/artist_genres_cache.json").expanduser()
        genre_cache._LOADED = None
        self.tmp.cleanup()

    def test_artist_404_falls_back_to_search_and_writes_cache(self):
        api = _Api(rows={}, search={"Avicii": ["dance pop", "edm"]})
        genres, src = resolve([("a1", "Avicii")], api, "Wake Me Up")
        self.assertEqual(genres, ["dance pop", "edm"])
        self.assertEqual(src, "spotify_search")
        self.assertEqual(api.calls[0][0], "artists")          # 先试批量
        self.assertEqual(api.calls[1], ("search", "Avicii"))  # 再走 search
        stored = json.loads(self.path.read_text())
        self.assertEqual(stored["a1"]["genres"], ["dance pop", "edm"])

    def test_batch_issue_merges_every_collaborator(self):
        api = _Api(rows={"a1": ["hip hop"], "a2": ["trap"]})
        genres, src = spotify_genres(api, [("a1", "A"), ("a2", "B")])
        self.assertEqual(genres, ["hip hop", "trap"])
        self.assertEqual(src, "spotify_artist")

    def test_cache_hit_skips_network_then_explicit_empty_goes_lookup(self):
        genre_cache.put("a1", ["hard rock"])
        api = _Api()
        genres, src = resolve([("a1", "AC/DC")], api, "Thunderstruck")
        self.assertEqual((genres, src), (["hard rock"], "cache"))
        self.assertEqual(api.calls, [])

        genre_cache.put("a2", [])                            # Spotify 明确给空数组
        genres, src = resolve([("a2", "AC/DC")], api, "Thunderstruck")
        self.assertEqual(src, "lookup")                      # 走 MusicBrainz/本地词典
        self.assertTrue(genres)


class GenreLogTest(unittest.TestCase):
    def test_log_line_carries_template_and_source(self):
        from music.metadata import Playback, PlaybackWorker

        worker = object.__new__(PlaybackWorker)
        worker._genre_logged = ""
        playback = Playback("Wake Me Up", "Avicii", "True", True,
                            genres=("dance pop", "edm"), genre_src="spotify_search")
        import contextlib
        import io

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            worker._log_genre(playback, "spotify_search")
        line = buf.getvalue()
        self.assertIn("混音模板=edm", line)
        self.assertIn("src=spotify_search", line)
        self.assertIn("预设=edm", line)


if __name__ == "__main__":
    unittest.main()
