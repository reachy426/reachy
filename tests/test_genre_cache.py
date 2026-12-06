"""艺人曲风缓存：30 天 TTL、空结果也算命中、原子写权限。"""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from music import genre_cache


class CacheTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "artist_genres_cache.json"
        self.enterContext(mock.patch.object(genre_cache, "PATH", self.path))
        genre_cache.clear()
        self.enterContext(mock.patch.object(genre_cache, "_LOADED", None))

    def tearDown(self):
        self.dir.cleanup()

    def test_roundtrip_and_empty_result_cached(self):
        genre_cache.put("abc", ["classic rock", "hard rock"])
        genre_cache.put("empty", [])
        self.assertEqual(genre_cache.get("abc"), ["classic rock", "hard rock"])
        self.assertEqual(genre_cache.get("empty"), [])
        self.assertIsNone(genre_cache.get("unknown"))

    def test_ttl_is_thirty_days(self):
        self.assertEqual(genre_cache.TTL, 30 * 86400.0)

    def test_expired_entry_is_miss(self):
        genre_cache.put("abc", ["funk"])
        data = json.loads(self.path.read_text())
        data["abc"]["at"] = time.time() - genre_cache.TTL - 60
        self.path.write_text(json.dumps(data))
        with mock.patch.object(genre_cache, "_LOADED", None):
            self.assertIsNone(genre_cache.get("abc"))

    def test_file_is_private(self):
        genre_cache.put("abc", ["rock"])
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
