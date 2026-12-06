"""经典摇滚/放克/爵士/灵魂乐离线兜底：网络为空也不掉进 indie。"""
import unittest
from unittest import mock

from music import genre_lookup
from music.classifier import classify_genres


def _offline(_request, timeout=3):
    raise OSError("offline")


class FallbackTest(unittest.TestCase):
    def setUp(self):
        genre_lookup.clear_cache()
        self.enterContext(mock.patch.object(genre_lookup, "MIN_INTERVAL", 0.0))
        self.enterContext(mock.patch.object(genre_lookup, "_throttle"))

    def test_artist_dictionary_beats_network(self):
        with mock.patch.object(genre_lookup.urllib.request, "urlopen", _offline):
            self.assertIn("classic rock", genre_lookup.lookup("Creedence Clearwater Revival", "Fortunate Son"))
            self.assertIn("hard rock", genre_lookup.lookup("AC/DC", "Back In Black"))
            self.assertIn("blues rock", genre_lookup.lookup("Eric Clapton", "Layla"))
            self.assertTrue(any("jazz" in tag for tag in genre_lookup.lookup("Steely Dan", "Aja")))

    def test_artist_preset_covers_ambiguous_tags(self):
        cases = {
            "Creedence Clearwater Revival": "rock",
            "AC/DC": "rock",
            "Eric Clapton": "rock",
            "James Brown": "funk",        # funk/soul 同分 → 显式预设
            "Stevie Wonder": "rnb",
            "Miles Davis": "jazz",
            "Celine Dion": None,          # 未知艺人交给标签/DSP
        }
        with mock.patch.object(genre_lookup.urllib.request, "urlopen", _offline):
            for artist, preset in cases.items():
                self.assertEqual(genre_lookup.preset_for(artist), preset, artist)

    def test_fallback_tags_are_never_empty_for_known_artists(self):
        with mock.patch.object(genre_lookup.urllib.request, "urlopen", _offline):
            for artist in ("Creedence Clearwater Revival", "AC/DC", "James Brown", "Miles Davis"):
                tags = genre_lookup.lookup(artist, "任何一首")
                self.assertTrue(tags, artist)
                self.assertGreater(len(classify_genres(list(tags))), 0)

    def test_unknown_artist_still_falls_back_to_network(self):
        with mock.patch.object(genre_lookup, "fallback", return_value=()):
            self.assertEqual(genre_lookup.fallback("Nobody At All"), ())
            with mock.patch.object(genre_lookup.urllib.request, "urlopen", _offline):
                self.assertEqual(genre_lookup.lookup("Nobody At All", "Track"), ())


if __name__ == "__main__":
    unittest.main()
