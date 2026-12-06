"""载荷扩展：kind/volume/进度、音量三档、arc、夜间钳位与状态行。"""
import contextlib
import io
import math
import unittest

from motion.audio_dsp import Features
from motion.groove import Groove
from music.applescript import parse_applescript
from music.director import Director, arc_gain
from music.loop import format_status, style_for
from music.metadata import Playback, SpotifySource
from music.presets import NECK_LIMIT, PRESETS, clamp_neck, is_night, volume_gain
from music.spotify import SpotifyWebApi


class _Api(SpotifyWebApi):
    def __init__(self, payload, playing_type="track"):
        super().__init__("client")
        self.payload = payload
        self.playing_type = playing_type
        self.calls = []

    def _call(self, method, path, *, params=None, body=None, allow_401=True,
              allow_404=False):
        self.calls.append(path)
        return 200, dict(self.payload, currently_playing_type=self.playing_type)

    def genre_rows(self, artist_ids):
        return {artist_id: ["funk"] for artist_id in artist_ids}

    def search_genres(self, name, artist_id=""):
        return []


def _payload(item_type="track", volume=70):
    item = {"type": item_type, "id": "id-1", "name": "Song", "duration_ms": 240_000,
            "artists": [{"name": "Artist", "id": "a1"}], "album": {"name": "Album"}}
    if item_type == "episode":
        item = {"type": "episode", "id": "ep-1", "name": "Show Ep",
                "duration_ms": 3_600_000, "show": {"name": "Podcast", "publisher": "Host"}}
    return {"is_playing": True, "progress_ms": 30_000, "item": item,
            "device": {"volume_percent": volume, "type": "MacBook"}}


class SpotifyPayloadTest(unittest.TestCase):
    def test_player_endpoint_maps_track_fields(self):
        api = _Api(_payload())
        raw = api.currently_playing()
        assert raw is not None
        self.assertEqual(api.calls, ["/me/player"])
        self.assertEqual(raw["kind"], "track")
        self.assertEqual(raw["volume"], 70)
        self.assertEqual((raw["progress_ms"], raw["duration_ms"]), (30_000, 240_000))
        self.assertEqual(raw["device_type"], "MacBook")

    def test_episode_and_ad_kinds(self):
        episode = _Api(_payload("episode")).currently_playing()
        assert episode is not None
        self.assertEqual(episode["kind"], "episode")
        ad = _Api(_payload(), playing_type="ad").currently_playing()
        assert ad is not None
        self.assertEqual(ad["kind"], "ad")

    def test_source_builds_playback_with_volume_and_progress(self):
        source = SpotifySource(_Api(_payload()))
        playback = source.poll()
        assert playback is not None
        self.assertEqual((playback.volume, playback.progress_ms, playback.duration_ms,
                          playback.device_type), (70, 30_000, 240_000, "MacBook"))


class AppleVolumeTest(unittest.TestCase):
    def test_volume_parsed_and_clamped(self):
        parsed = parse_applescript("playing|S|A|Al|64")
        assert parsed is not None
        self.assertEqual(parsed.volume, 64)
        loud = parse_applescript("playing|S|A|Al|130")
        assert loud is not None
        self.assertEqual(loud.volume, 100)
        empty = parse_applescript("playing|S|A|Al|")
        assert empty is not None
        self.assertIsNone(empty.volume)
        bare = parse_applescript("playing|S|A|Al")
        assert bare is not None
        self.assertIsNone(bare.volume)


class VolumeGainTest(unittest.TestCase):
    def test_three_tiers(self):
        self.assertEqual(volume_gain(10), 0.35)
        self.assertEqual(volume_gain(25), 0.35)
        self.assertAlmostEqual(volume_gain(26), 0.75)
        self.assertAlmostEqual(volume_gain(65), 1.0)
        self.assertAlmostEqual(volume_gain(66), 1.0)
        self.assertAlmostEqual(volume_gain(100), 1.2, places=3)
        self.assertEqual(volume_gain(None), 0.85)
        self.assertEqual(volume_gain(0), 0.85)
        self.assertTrue(is_night(25) and not is_night(26))

    def test_night_forces_zero_body_and_pitch_cap(self):
        preset = style_for("funk", 12)
        self.assertEqual(preset.body_yaw, 0.0)
        self.assertLessEqual(preset.pitch, 7.0)
        day = style_for("funk", 70)
        self.assertEqual(day.body_yaw, PRESETS["funk"].body_yaw)


class ArcTest(unittest.TestCase):
    def test_intro_mid_outro(self):
        self.assertAlmostEqual(arc_gain(0, 240_000), 0.45)
        self.assertAlmostEqual(arc_gain(6_000, 240_000), 0.725)
        self.assertAlmostEqual(arc_gain(12_000, 240_000), 1.0)
        self.assertAlmostEqual(arc_gain(120_000, 240_000), 1.0)
        self.assertAlmostEqual(arc_gain(234_000, 240_000), 0.75)
        self.assertAlmostEqual(arc_gain(240_000, 240_000), 0.5)
        self.assertEqual(arc_gain(5_000, 0), 1.0)  # 无时长信息


class _Features(Features):
    pass


class DirectorKindTest(unittest.TestCase):
    def _play(self, kind="track", progress=60_000, duration=240_000):
        return Playback("N", "A", "Al", True, track_id=f"{kind}-1", kind=kind,
                        progress_ms=progress, duration_ms=duration, volume=70)

    def test_episode_keeps_voice_block_but_no_groove(self):
        director = Director()
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            decision = director.tick(self._play("episode"), None, 0.0)
        self.assertTrue(decision.music_mode)
        self.assertFalse(decision.groove)
        self.assertIn("播客模式：静音陪伴", buffer.getvalue())

    def test_ad_pauses_groove_then_recovers(self):
        director = Director()
        with contextlib.redirect_stdout(io.StringIO()):
            ad = director.tick(self._play("ad"), None, 0.0)
            back = director.tick(self._play("track"), None, 1.0)
        self.assertFalse(ad.groove)
        self.assertTrue(back.groove)
        self.assertAlmostEqual(back.arc, 1.0)


class PresetExpressionTest(unittest.TestCase):
    def test_all_presets_stay_safe_at_full_volume(self):
        groove = Groove()
        groove.active = True
        groove.tension = 1.2
        features = Features(1, 0.2, 0.6, 1.2, False)
        for name in PRESETS:
            with self.subTest(preset=name):
                preset = style_for(name, 100)
                for t in (0.0, 0.4, 1.1):
                    pitch, yaw, roll, right, left = groove.pose_at(
                        t, features, preset, gain=volume_gain(100))
                    self.assertLessEqual(abs(pitch), math.radians(13) + 1e-9)
                    self.assertLessEqual(abs(yaw), math.radians(20) + 1e-9)
                    self.assertLessEqual(abs(roll), math.radians(9) + 1e-9)
                    self.assertLessEqual(abs(right), math.radians(30) + 1e-9)
                    self.assertLessEqual(abs(left), math.radians(30) + 1e-9)
                    head, body = clamp_neck(math.radians(20), math.radians(preset.body_yaw))
                    self.assertLessEqual(abs(math.degrees(head) - math.degrees(body)),
                                         NECK_LIMIT + 1e-9)

    def test_presets_are_physically_distinct(self):
        self.assertGreater(PRESETS["funk"].roll, PRESETS["hiphop"].roll)
        self.assertGreater(PRESETS["edm"].low, PRESETS["ambient"].low)
        self.assertLess(PRESETS["rock"].pitch_offset, 0.0)  # 微仰角
        self.assertGreater(PRESETS["hiphop"].pitch_offset, 0.0)
        self.assertGreater(PRESETS["hiphop"].roll_offset, 0.0)  # 微歪头
        self.assertLess(PRESETS["ambient"].sway_hz, PRESETS["edm"].sway_hz)
        self.assertFalse(PRESETS["funk"].antenna_phase)  # 反相
        self.assertTrue(PRESETS["indie"].antenna_phase)
        self.assertEqual(PRESETS["ambient"].accent_beats, 0)  # 禁用瞬态


class StatusVolumeTest(unittest.TestCase):
    def test_status_line_shows_volume_multiplier_and_kind(self):
        groove = Groove()
        groove.bpm, groove.locked = 116.0, True
        features = _Features(1, 0.042, 0.2, 1.1, False)
        line = format_status("funk", "Track", 116.0, groove, features,
                             volume=70, gain=1.04, kind="track")
        self.assertIn("vol=70%×1.04", line)
        self.assertNotIn("type=", line)
        episode = format_status("ambient", "Pod", 95.0, groove, features,
                                volume=None, gain=0.85, kind="episode")
        self.assertIn("vol=--×0.85", episode)
        self.assertIn("type=episode", episode)


if __name__ == "__main__":
    unittest.main()
