"""导演状态机 + 六套预设 + 状态行：新曲脉冲、暂停淡出、None 不伪造暂停。"""
import math
import unittest

import numpy as np

from motion.audio_dsp import Features
from motion.groove import Groove
from music.classifier import classify_dsp, classify_genres
from music.director import Director, track_key
from music.loop import estimate_bpm, format_status
from music.metadata import Playback
from music.presets import NECK_LIMIT, ORDER, PRESETS, clamp_neck


def _play(name="Song", playing=True, track_id="t1", genres=()):
    return Playback(name, "Artist", "Album", playing, track_id=track_id, genres=tuple(genres))


class PresetTest(unittest.TestCase):
    def test_twelve_presets_are_legal(self):
        self.assertEqual(set(PRESETS), {"funk", "edm", "rock", "hiphop", "indie", "ambient",
                                        "jazz", "house", "rnb", "latin", "synthwave", "folk"})
        for name, preset in PRESETS.items():
            with self.subTest(preset=name):
                self.assertLessEqual(preset.pitch, 20.0)
                self.assertLessEqual(preset.roll, 20.0)
                self.assertLessEqual(preset.body_yaw, 10.0)
                self.assertLessEqual(preset.antenna, 30.0)
                self.assertTrue(0.0 <= preset.low <= 2.0)
                self.assertTrue(0.0 <= preset.head_lag <= 1.0)
                self.assertGreater(preset.sway_hz, 0.0)

    def test_rotation_order_cycles_all_twelve(self):
        self.assertEqual(ORDER, ("funk", "edm", "rock", "hiphop", "indie", "ambient",
                                 "jazz", "house", "rnb", "latin", "synthwave", "folk"))
        director = Director()
        director._preset = "funk"
        seen = [director.rotate_preset() for _ in range(12)]
        self.assertEqual(seen, ["edm", "rock", "hiphop", "indie", "ambient", "jazz",
                                "house", "rnb", "latin", "synthwave", "folk", "funk"])

    def test_neck_guard_limits_relative_yaw(self):
        head, body = clamp_neck(math.radians(90), math.radians(5))
        self.assertLessEqual(abs(math.degrees(head) - math.degrees(body)), NECK_LIMIT + 1e-9)
        head, body = clamp_neck(math.radians(10), math.radians(5))
        self.assertAlmostEqual(math.degrees(head), 10.0)


class ClassifierTest(unittest.TestCase):
    def test_genre_longest_match_and_margin(self):
        self.assertEqual(classify_genres(["hard rock"])[0], "rock")
        self.assertEqual(classify_genres(["hip hop", "trap"])[0], "hiphop")
        self.assertIsNone(classify_genres(["rock", "indie"])[0])  # 分差 < 0.2 → DSP
        self.assertIsNone(classify_genres([])[0])

    def test_new_genre_keywords_classify(self):
        cases = {
            "bossa nova": "jazz",
            "deep house": "house",
            "neo soul": "rnb",
            "reggaeton": "latin",
            "synthwave": "synthwave",
            "singer-songwriter": "folk",
            "post-rock": "folk",
            "afrobeats": "latin",
            "nu disco": "house",  # 跨曲风最长匹配压过 funk 的 disco
        }
        for genre, expected in cases.items():
            with self.subTest(genre=genre):
                self.assertEqual(classify_genres([genre])[0], expected)
        self.assertIsNone(classify_genres(["house", "latin"])[0])  # 分差 < 0.2

    def test_dsp_fallback_rules(self):
        self.assertEqual(classify_dsp(128, 0.6), "edm")
        self.assertEqual(classify_dsp(92, 0.6), "hiphop")
        self.assertEqual(classify_dsp(100, 0.45), "funk")
        self.assertEqual(classify_dsp(70, 0.1), "ambient")


class DirectorTest(unittest.TestCase):
    def test_new_track_pulse_and_single_preset_lock(self):
        director = Director(classify_wait=0.0, classify_max=0.0)
        decision = director.tick(_play(genres=["funk"]), None, 0.0)
        self.assertTrue(decision.music_mode)
        self.assertEqual(decision.preset, "funk")
        self.assertGreater(director._pulse(0.1), 0.0)      # 换歌上挑脉冲
        self.assertEqual(director._pulse(0.0), 0.0)
        later = director.tick(_play(genres=["rock"]), None, 0.6)
        self.assertEqual(later.preset, "funk")             # 同曲不重判
        new = director.tick(_play(track_id="t2", genres=["rock"]), None, 1.0)
        self.assertEqual(new.preset, "rock")
        self.assertGreater(director._pulse(1.1), 0.0)  # 新曲上挑脉冲在 0.25s 内爬升

    def test_pause_exits_mode_and_none_does_not_fake_pause(self):
        director = Director()
        director.tick(_play(), None, 0.0)
        paused = director.tick(_play(playing=False), None, 1.0)
        self.assertFalse(paused.music_mode)
        self.assertTrue(paused.paused)
        unknown_idle = director.tick(None, Features(1, 0.05, 0.1, 1.0, False), 2.0)
        self.assertIsNone(unknown_idle.music_mode)
        self.assertFalse(unknown_idle.paused)
        unknown_paused = director.tick(None, Features(2, 0.0, 0.0, 1.0, True), 3.0)
        self.assertTrue(unknown_paused.paused)
        self.assertIsNone(unknown_paused.music_mode)

    def test_user_stop_blocks_across_tracks_until_explicit_enter(self):
        director = Director()
        director.tick(_play(), None, 0.0)
        director.user_stop()
        blocked = director.tick(_play(), None, 1.0)
        self.assertFalse(blocked.music_mode)
        self.assertTrue(blocked.blocked)
        nxt = director.tick(_play(track_id="t9"), None, 3.0)
        self.assertFalse(nxt.music_mode)  # 换歌也不回拉
        paused = director.tick(_play(playing=False), None, 4.0)
        self.assertFalse(paused.blocked)  # 停止后锁解除
        resumed = director.tick(_play(track_id="t9"), None, 5.0)
        self.assertTrue(resumed.music_mode)  # 重新播放视为新会话

    def test_dsp_classification_after_wait(self):
        director = Director(classify_wait=0.5, classify_max=0.8)
        director.tick(_play(genres=()), None, 0.0)
        early = director.tick(_play(genres=()), None, 0.2)
        self.assertEqual(early.preset, "indie")  # 还没到等待时间
        done = director.tick(_play(genres=()), None, 0.9, bpm=128.0, low_ratio=0.6)
        self.assertEqual(done.preset, "edm")

    def test_track_key_prefers_id(self):
        self.assertEqual(track_key(_play(track_id="abc")), "abc")
        self.assertEqual(track_key(_play(track_id="")), "Song|Artist|Album")


class LockThrottleTest(unittest.TestCase):
    def test_lock_line_only_on_change_or_state_switch(self):
        import contextlib
        import io

        from motion.audio_dsp import AudioDsp
        from motion.groove import Groove

        dsp, groove = AudioDsp(), Groove()
        buffer = io.StringIO()

        def drive(seconds, bpm=120.0, start=0.0):
            period, t, nxt = 60.0 / bpm, start, start
            while t < start + seconds:
                hit = t >= nxt
                if hit:
                    nxt += period
                tt = np.arange(480) / 16000
                frame = (0.6 * np.sin(2 * np.pi * 80 * tt) if hit else 0.02 * np.sin(2 * np.pi * 400 * tt))
                groove.update(dsp.feed(frame.astype(np.float32), t), t, voice=False, allowed=True)
                t += 0.03

        with contextlib.redirect_stdout(buffer):
            drive(12.0)
            drive(12.0, start=12.0)  # 同一首继续：不应重复打印
        self.assertLessEqual(buffer.getvalue().count("[GROOVE] 锁拍"), 2)

    def test_estimate_survives_unlock(self):
        groove = Groove()
        self.assertEqual(estimate_bpm(groove), 95.0)
        groove.bpm = 137.0  # 曾经锁到 137，后来暂时失锁
        self.assertEqual(estimate_bpm(groove), 137.0)


class StatusLineTest(unittest.TestCase):
    def test_always_reports_estimated_bpm(self):
        groove = Groove()
        features = Features(1, 0.042, 0.2, 1.1, False)
        line = format_status("funk", "Track A", 95.0, groove, features)
        self.assertIn("曲风=funk", line)
        self.assertIn("曲目=Track A", line)
        self.assertIn("est=~95 BPM", line)
        self.assertIn("rms=0.042", line)
        groove.locked, groove.bpm, groove.confidence = True, 116.0, 0.52
        self.assertIn("est=~116 BPM", format_status("funk", "", 116.0, groove, features))
        self.assertIn("曲目=-", format_status("funk", "", 116.0, groove, features))


if __name__ == "__main__":
    unittest.main()
