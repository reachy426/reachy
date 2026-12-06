"""音乐表现层：限幅收敛、大动作冷却、主副歌张力、六预设细节。"""
import itertools
import math
import unittest
from unittest.mock import Mock

from motion.affect import Affect
from motion.audio_dsp import Features
from motion.beat_math import ENERGY_CHORUS, ENERGY_VERSE, energy_gain
from motion.gaze import GazeController
from motion.groove import Groove
from motion.idle import IdleAnimation
from motion.mixer import MotionMixer
from motion.talking import BodyCue, GestureOverlay, HeadLimiter, TalkingAnimation
from music.presets import PRESETS, Preset, get


def _features(seq=1, flux=0.9):
    return Features(seq, 0.2, flux, 1.2, False)


def _locked(bpm=118.0):
    groove = Groove()
    groove.active = True
    groove.locked = True
    groove.bpm = bpm
    groove.tension = 1.2
    return groove


class AccentGateTest(unittest.TestCase):
    def test_cooldown_suppresses_consecutive_transients(self):
        style = Preset(0.4, 6.0, 4.0, 0.0, 0.0, 1.0, 1.0, 0.6, 4.0, 0.5, 10.0,
                       True, 2.5, 4, 0.4, (0, 2), 2.2)
        groove = _locked(120.0)

        def transient_pitch(t: float, seq: int) -> float:
            loud = groove.pose_at(t, _features(seq, 0.9), style)[0]
            quiet = groove.pose_at(t, _features(seq + 100, 0.0), style)[0]
            return abs(loud - quiet)

        accent = transient_pitch(0.0, 1)  # 小节第 1 拍：触发重拍
        cooling = max(transient_pitch(t, 2) for t in (0.5, 1.0, 1.5, 2.0))
        self.assertLess(cooling, accent * 0.35)  # 冷却期压到 0.2×
        later = transient_pitch(4.0, 3)  # 冷却 + 跨 4 拍后的下一个小节重拍
        self.assertGreater(later, cooling)

    def test_continuous_kicks_accent_only_on_downbeats_with_gaps(self):
        groove = _locked(120.0)
        style = get("house")  # 4/4，第 1/3 拍可重拍，冷却 1.8s
        triggers, beats = [], []
        for step in range(400):  # 8 秒，每帧都给满低频
            t = step * 0.02
            groove.pose_at(t, _features(step, 1.0), style)
            if groove._accent_at == t:
                triggers.append(t)
                beats.append(int((t + groove._phase) * 120.0 / 60.0) % 4)
        self.assertGreaterEqual(len(triggers), 2)  # 8 秒内至少能重拍一次
        self.assertLessEqual(len(triggers), 4)     # 但绝不每拍连发
        for earlier, later in itertools.pairwise(triggers):
            self.assertGreaterEqual(later - earlier, 1.8 - 1e-9)
        self.assertTrue(all(beat in (0, 2) for beat in beats), beats)

    def test_ambient_has_no_transient(self):
        groove = _locked()
        ambient = get("ambient")
        quiet = groove.pose_at(0.3, _features(1, 0.0), ambient)
        loud = groove.pose_at(0.3, _features(2, 1.0), ambient)
        self.assertEqual(quiet, loud)

    def test_energy_layers_map_verse_to_chorus(self):
        self.assertAlmostEqual(energy_gain(0.0), ENERGY_VERSE)
        self.assertAlmostEqual(energy_gain(1.2), ENERGY_CHORUS)
        self.assertLess(energy_gain(0.5), energy_gain(1.0))
        groove = _locked()
        groove.tension = 0.4
        verse = abs(groove.pose_at(0.4, _features(1, 0.0), get("indie"))[0])
        groove.tension = 1.2
        chorus = abs(groove.pose_at(0.4, _features(2, 0.0), get("indie"))[0])
        self.assertGreater(chorus, verse)


class PresetDetailTest(unittest.TestCase):
    def test_funk_uses_anti_phase_antennas(self):
        groove = _locked()
        right, left = groove.pose_at(0.0, _features(1, 1.0), get("funk"))[3:]
        self.assertAlmostEqual(right + left, 2 * math.radians(10.0), delta=0.2)

    def test_hiphop_head_tilt_offset(self):
        groove = _locked()
        roll = groove.pose_at(0.0, _features(1, 0.0), get("hiphop"))[2]
        self.assertGreater(roll, 0.0)  # 微歪头来自 roll_offset

    def test_all_presets_stay_within_music_caps(self):
        for name in PRESETS:
            with self.subTest(preset=name):
                groove = _locked()
                for t in (0.0, 0.35, 0.9, 1.7):
                    pitch, _yaw, roll, right, left = groove.pose_at(
                        t, _features(1, 1.0), get(name), gain=1.2)
                    self.assertLessEqual(abs(pitch), math.radians(13) + 1e-9)
                    self.assertLessEqual(abs(roll), math.radians(9) + 1e-9)
                    self.assertLessEqual(abs(right), math.radians(30) + 1e-9)
                    self.assertLessEqual(abs(left), math.radians(30) + 1e-9)


class MixerCapTest(unittest.TestCase):
    def _mixer(self):
        return MotionMixer(IdleAnimation(Mock()), TalkingAnimation(), GazeController(6, 4),
                           GestureOverlay(), BodyCue(), HeadLimiter(), Affect(), seed=5)

    def test_music_caps_are_relaxed_but_safe(self):
        mixer = self._mixer()
        last = (0.0, 0.0)
        for step in range(160):
            dt = 0.02
            head, _antennas, body = mixer.compose(
                step * dt, dt, step * dt, speaking=False, rms=0.0, face=None, gaze_gain=0.0,
                groove=(math.radians(20), math.radians(18), math.radians(15),
                        math.radians(30), math.radians(-30)))
            yaw = math.degrees(math.atan2(head[1, 0], head[0, 0]))
            pitch = math.degrees(math.atan2(-head[2, 0], math.hypot(head[0, 0], head[1, 0])))
            self.assertLessEqual(abs(yaw), 15.0 + 1e-6)
            self.assertLessEqual(abs(pitch), 18.0 + 1e-6)
            self.assertLessEqual(math.dist(last, (yaw, pitch)), 40.0 * dt + 1e-6)
            last = (yaw, pitch)
            self.assertLessEqual(
                abs(math.degrees(math.atan2(head[1, 0], head[0, 0])) - math.degrees(body)), 60.0)

    def test_single_pulse_may_touch_physical_cap(self):
        mixer = self._mixer()
        peak = 0.0
        for step in range(120):
            dt = 0.02
            head, _a, _b = mixer.compose(
                step * dt, dt, step * dt, speaking=False, rms=0.0, face=None, gaze_gain=0.0,
                groove=(math.radians(20), 0.0, 0.0, 0.0, 0.0), music_pulse=True)
            peak = max(peak, abs(math.degrees(
                math.atan2(-head[2, 0], math.hypot(head[0, 0], head[1, 0])))))
        self.assertLessEqual(peak, 20.0 + 1e-6)
        self.assertGreater(peak, 18.0)  # 重拍可触及物理上限

    def test_non_music_caps_unchanged(self):
        mixer = self._mixer()
        for step in range(80):
            dt = 0.02
            head, _a, _b = mixer.compose(
                step * dt, dt, step * dt, speaking=True, rms=1.0, face=(1.0, 1.0), gaze_gain=1.0)
            pitch = abs(math.degrees(
                math.atan2(-head[2, 0], math.hypot(head[0, 0], head[1, 0]))))
            self.assertLessEqual(pitch, 4.0 + 1e-6)


if __name__ == "__main__":
    unittest.main()
