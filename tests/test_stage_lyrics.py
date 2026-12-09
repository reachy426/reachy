from dataclasses import replace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch
from urllib.error import URLError

from music.applescript import parse_applescript
from music.metadata import Playback
from music.stage_lyrics import StageLyrics, _lookup, parse_lrc


class ProviderTests(TestCase):
    def setUp(self):
        _lookup.cache_clear()
        self.addCleanup(_lookup.cache_clear)

    def test_lrc_repeated_tags_offset_and_gap(self):
        self.assertEqual(parse_lrc("[offset:-50]\n[00:01.5][00:02.500] A\n[00:03]"),
                         ((1450, "A"), (2450, "A"), (2950, "")))

    def test_lyrica_fallback_on_missing_synced_lyrics_or_outage(self):
        fallback = {"data": {"timed_lyrics": [
            {"text": "A", "start_time": 2000, "end_time": 3000},
            {"text": "B", "start_time": 5000, "end_time": 6000},
        ]}}
        for primary in ({"syncedLyrics": None}, URLError("unreachable")):
            _lookup.cache_clear()
            with self.subTest(primary=primary), patch("music.stage_lyrics._json", side_effect=[primary, fallback]) as call:
                rows = _lookup("Test", "Artist", "Album", 220_000)
                self.assertEqual(rows, ((2000, "A"), (3000, ""), (5000, "B"), (6000, "")))
                self.assertEqual(_lookup("Test", "Artist", "Album", 220_000), rows)
                self.assertEqual(call.call_count, 2)
                self.assertIn("/lyrics/?", call.call_args.args[0])

    def test_valid_lrclib_does_not_contact_lyrica(self):
        with patch("music.stage_lyrics._json", return_value={"syncedLyrics": "[00:01.00] A"}) as call:
            self.assertEqual(_lookup("Test", "Artist", "Album", 220_000), ((1000, "A"),))
            call.assert_called_once()

    def test_local_playback_progress_and_duration_units(self):
        for player, duration in (("Spotify", "180250"), ("Music", "180,25")):
            playback = parse_applescript(f"playing|Song|Artist|Al|50\nREACHY-TIME|12,50|{duration}", player)
            assert playback is not None
            self.assertEqual((playback.progress_ms, playback.duration_ms), (12_500, 180_250))


class PlaybackTests(IsolatedAsyncioTestCase):
    async def test_artwork_uses_current_player_and_clears_on_stop(self):
        events = []
        stage = StageLyrics(lambda kind, **data: events.append(data))
        url = "https://i.scdn.co/image/cover"
        playback = parse_applescript(f"playing|Song|Artist|Al|50\nREACHY-ART|{url}", "Spotify")
        assert playback is not None
        stage.tick(playback, playback.sampled_at, active=True)
        stage.tick(replace(playback, device_type="Music"), playback.sampled_at, active=True)
        stage.tick(playback, playback.sampled_at, active=False)
        self.assertEqual([event.get("artwork") for event in events], [url, ("Song", "Artist", "Al"), None])

    async def test_sync_seek_pause_and_offline(self):
        events = []
        stage = StageLyrics(lambda kind, **data: events.append((kind, data["title"], data["line"])))
        playback = Playback("Track", "Artist", "Album", True, duration_ms=8000, sampled_at=20.0)
        with patch.dict("os.environ", {"REACHY_OFFLINE": "0"}), \
                patch("music.stage_lyrics._lookup", return_value=((1000, "A"), (3000, "B"))) as lookup:
            stage.tick(playback, 20.0, active=True)
            pending = stage._pending
            assert pending is not None
            await pending
            stage.tick(playback, 21.5, active=True)
            stage.tick(playback, 21.6, active=True)
            stage.tick(replace(playback, sampled_at=22.0, progress_ms=3500), 22.0, active=True)
            stage.tick(replace(playback, is_playing=False), 22.5, active=True)
            with patch.dict("os.environ", {"REACHY_OFFLINE": "1"}):
                stage.tick(playback, 23, active=True)
                stage.tick(replace(playback, name="Next", duration_ms=0), 24, active=True)
            stage.tick(playback, 25, active=False)
            lookup.assert_called_once()
        self.assertEqual(events, [
            ("music_lyrics", "Track", ""), ("music_lyrics", "Track", "A"), ("music_lyrics", "Track", "B"),
            ("music_lyrics", "", ""), ("music_lyrics", "Track", ""), ("music_lyrics", "Next", ""),
            ("music_lyrics", "", ""),
        ])
