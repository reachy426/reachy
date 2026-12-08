from dataclasses import replace
from unittest import TestCase

from app.events import EventBus
from motion.drum_events import DrumEvent, Features
from music.stage_beats import StageBeats


class StageBeatsTest(TestCase):
    def setUp(self):
        self.bus = EventBus()
        self.beats = StageBeats(self.bus.emit)
        self.frame = Features(0, 0.2, 0.0, 1.0, False)

    def test_kick_and_strong_accent_are_independent(self):
        self.beats(replace(self.frame, seq=1, snare=0.95, kick=0.45), 1.0, active=True)
        self.beats(replace(self.frame, seq=2, kick=0.9), 1.5, active=True)
        self.beats(replace(self.frame, seq=3, snare=0.4, hat=1), 1.8, active=True)
        self.beats(replace(self.frame, seq=4, tom=1), 2.0, active=True)
        events = self.bus.since()
        self.assertTrue(all(row["type"] == "music_beat" for row in events))
        self.assertEqual([row["data"] for row in events], [
            {"kick": 0.45, "accent": 0.95}, {"kick": 0.9, "accent": 0.0},
            {"kick": 0.0, "accent": 0.9},
        ])

    def test_onsets_deduplicate_across_frames_and_pause(self):
        onset = DrumEvent(1.0, "kick", 0.5, 0.9)
        hit = replace(self.frame, kick=0.5, events=(onset,))
        self.beats(hit, 1.0, active=True)
        self.beats(hit, 1.02, active=True)
        self.beats(replace(hit, seq=1), 1.04, active=True)
        self.beats(replace(hit, seq=2, paused=True), 1.5, active=True)
        self.beats(replace(hit, seq=3), 2.0, active=True)
        self.assertEqual([row["data"] for row in self.bus.since()], [
            {"kick": 0.5, "accent": 0.36}, {"reset": True},
        ])

    def test_off_mode_has_no_beats_and_a_strong_kick_can_accent(self):
        hit = replace(self.frame, kick=1.0)
        self.beats(hit, 1.0, active=False)
        self.beats(hit, 1.02, active=True)
        self.beats(replace(hit, seq=1), 1.5, active=True)
        self.beats(replace(hit, seq=1), 1.52, active=False)
        self.assertEqual([row["data"] for row in self.bus.since()], [
            {"kick": 1.0, "accent": 0.72}, {"reset": True},
        ])
