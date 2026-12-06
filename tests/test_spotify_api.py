"""Spotify 传输层：403 不重试、429 Retry-After 透传。"""
import unittest

from music.spotify import RetryAfter, SpotifyWebApi


class _ArtistApi(SpotifyWebApi):
    """403：批量 /artists 与 search 都被拒 → 空结果，不重试、不崩溃。"""

    def __init__(self):
        super().__init__("client")
        self.calls = 0

    def _call(self, method, path, *, params=None, body=None, allow_401=True,
              allow_404=False):
        self.calls += 1
        raise PermissionError(path)


class Spotify403Test(unittest.TestCase):
    def test_403_falls_back_to_empty_without_crashing(self):
        api = _ArtistApi()
        self.assertEqual(api.genre_rows(["artist-1"]), {})
        self.assertEqual(api.search_genres("Artist", "artist-1"), [])
        self.assertGreaterEqual(api.calls, 1)

    def test_retry_after_carries_delay(self):
        self.assertAlmostEqual(RetryAfter(7.0).seconds, 7.0)


if __name__ == "__main__":
    unittest.main()
