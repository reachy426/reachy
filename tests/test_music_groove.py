"""音乐表现层：底鼓/军鼓大动作、折射冷却、主副歌张力与安全边界。"""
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
from music.presets import PRESETS, get


def _features(seq=1, flux=0.9, kick=0.0, snare=0.0):
    return Features(seq, 0.2, flux, 1.2, False, snare, kick)


def _locked(bpm=118.0):
    groove = Groove()
    groove.active = True
    groove.locked = True
    groove.bpm = bpm
    groove.tension = 1.2
    return groove


class HitGateTest(unittest.TestCase):
    def test_kick_hits_are_spaced_by_refractory(self):
        groove = _locked()
        style = get("house")
        hits = []
        for step in range(120):  # 2.4s，每帧都给强底鼓
            t = step * 0.02
            before = groove._kick_at
            groove.pose_at(t, _features(step, kick=1.0), style)
            if groove._kick_at != before:
                hits.append(t)
        self.assertGreaterEqual(len(hits), 3)
        self.assertLessEqual(len(hits), 11)     # 不到每帧/每拍乱砸
        for earlier, later in itertools.pairwise(hits):
            self.assertGreaterEqual(later - earlier, 0.22 - 1e-9)

    def test_ambient_has_no_kick_or_snare(self):
        groove = _locked()
        quiet = groove.pose_at(0.3, _features(1, 0.0, 0.0, 0.0), get("ambient"))
        loud = groove.pose_at(0.3, _features(2, 1.0, 1.0, 1.0), get("ambient"))
        self.assertEqual(quiet, loud)

    def test_energy_layers_map_verse_to_chorus(self):
        self.assertAlmostEqual(energy_gain(0.0), ENERGY_VERSE)
        self.assertAlmostEqual(energy_gain(1.2), ENERGY_CHORUS)
        groove = _locked()
        groove.tension = 0.4
        verse = abs(groove.pose_at(0.4, _features(1, 0.0), get("indie"))[0])
        groove.tension = 1.2
        chorus = abs(groove.pose_at(0.4, _features(2, 0.0), get("indie"))[0])
        self.assertGreater(chorus, verse)


class PresetDetailTest(unittest.TestCase):
    def test_funk_uses_anti_phase_antennas(self):
        groove = _locked()
        right, left = groove.pose_at(0.0, _features(1, 1.0, 0.0, 0.0), get("funk"))[3:]
        self.assertAlmostEqual(right + left, 2 * math.radians(10.0), delta=0.35)

    def test_hiphop_head_tilt_offset(self):
        groove = _locked()
        roll = groove.pose_at(0.0, _features(1, 0.0), get("hiphop"))[2]
        self.assertGreater(roll, 0.0)

    def test_all_presets_stay_within_physical_caps(self):
        for name in PRESETS:
            with self.subTest(preset=name):
                groove = _locked()
                for t in (0.0, 0.35, 0.9, 1.7):
                    pitch, _yaw, roll, right, left = groove.pose_at(
                        t, _features(1, 1.0, 1.0, 1.0), get(name), gain=1.2)
                    self.assertLessEqual(abs(pitch), math.radians(20) + 1e-9)
                    self.assertLessEqual(abs(roll), math.radians(25) + 1e-9)
                    self.assertLessEqual(abs(right), math.radians(35) + 1e-9)
                    self.assertLessEqual(abs(left), math.radians(35) + 1e-9)


class MixerCapTest(unittest.TestCase):
    """头部幅度/包络上限：这些用例要头部参与律动，显式全开部位掩码。"""

    def setUp(self):
        import config as cfg

        self._saved = cfg.config.music_move_parts
        object.__setattr__(cfg.config, "music_move_parts", "all")

    def tearDown(self):
        import config as cfg

        object.__setattr__(cfg.config, "music_move_parts", self._saved)

    def _mixer(self):
        return MotionMixer(IdleAnimation(Mock()), TalkingAnimation(), GazeController(6, 4),
                           GestureOverlay(), BodyCue(), HeadLimiter(), Affect(), seed=5)

    def test_music_caps_are_physical_limits(self):
        mixer = self._mixer()
        last = (0.0, 0.0)
        for step in range(200):
            dt = 0.02
            head, _antennas, body = mixer.compose(
                step * dt, dt, step * dt, speaking=False, rms=0.0, face=None, gaze_gain=0.0,
                groove=(math.radians(20), math.radians(15), math.radians(15),
                        math.radians(35), math.radians(-35)),
                hit=(math.radians(20), math.radians(15), math.radians(15),
                     math.radians(35), math.radians(-35)), preset="edm")
            yaw = math.degrees(math.atan2(head[1, 0], head[0, 0]))
            pitch = math.degrees(math.atan2(-head[2, 0], math.hypot(head[0, 0], head[1, 0])))
            self.assertLessEqual(abs(yaw), 15.0 + 1e-6)
            self.assertLessEqual(abs(pitch), 18.0 + 1e-6)
            self.assertLessEqual(math.dist(last, (yaw, pitch)), 180.0 * dt + 1e-6)
            last = (yaw, pitch)
            self.assertLessEqual(
                abs(math.degrees(math.atan2(head[1, 0], head[0, 0])) - math.degrees(body)), 60.0)
        self.assertGreater(last[1], 2.0)   # 预算 25/75 下仍要有可见点头

    def test_joint_pitch_roll_envelope_and_single_exit(self):
        """sway+hit 都满幅时仍满足 |pitch|+|roll| ≤ 24°（Stewart 联合包络）。"""
        mixer = self._mixer()
        for step in range(120):
            dt = 0.02
            head, antennas, _body = mixer.compose(
                step * dt, dt, step * dt, speaking=False, rms=0.0, face=None,
                gaze_gain=0.0,
                groove=(math.radians(25), math.radians(25), math.radians(25),
                        math.radians(40), math.radians(-40)),
                hit=(math.radians(25), math.radians(25), math.radians(25),
                     math.radians(40), math.radians(-40)), preset="metal")
            pitch = abs(math.degrees(
                math.atan2(-head[2, 0], math.hypot(head[0, 0], head[1, 0]))))
            roll = abs(math.degrees(math.atan2(head[2, 1], head[2, 2])))
            self.assertLessEqual(pitch, 18.0 + 1e-6)
            self.assertLessEqual(roll, 18.0 + 1e-6)
            self.assertLessEqual(pitch + roll, 24.0 + 1e-6)
            self.assertEqual(len(antennas), 2)
        self.assertGreater(pitch, 1.0)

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
