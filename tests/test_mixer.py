"""三层混合器：叠加后仍受 6°/4°/12°/s 硬限幅，打盹与情绪影响 L0。"""
import math
import unittest
from unittest.mock import Mock

import numpy as np

from motion.affect import Affect
from motion.gaze import GazeController
from motion.idle import IdleAnimation
from motion.mixer import MotionMixer
from motion.talking import BodyCue, GestureOverlay, HeadLimiter, TalkingAnimation


def _pose_deg(head):
    """(yaw, pitch, roll) 角度，供宠物层断言。"""
    yaw = math.degrees(math.atan2(head[1, 0], head[0, 0]))
    pitch = math.degrees(math.atan2(-head[2, 0], math.hypot(head[0, 0], head[1, 0])))
    roll = math.degrees(math.atan2(head[2, 1], head[2, 2]))
    return yaw, pitch, roll


def _yaw_pitch(head):
    yaw = math.atan2(head[1, 0], head[0, 0])
    pitch = math.atan2(-head[2, 0], math.hypot(head[0, 0], head[1, 0]))
    return math.degrees(yaw), math.degrees(pitch)


class MixerTest(unittest.TestCase):
    def _mixer(self, affect=None, seed=7):
        affect = affect or Affect(doze_after=60)
        return MotionMixer(IdleAnimation(Mock()), TalkingAnimation(), GazeController(6, 4),
                           GestureOverlay(), BodyCue(), HeadLimiter(), affect, seed=seed)

    def test_layers_stay_inside_hard_caps_and_rate(self):
        mixer = self._mixer()
        mixer.overlay.trigger("surprise", 0.0)
        last = (0.0, 0.0)
        for step in range(120):
            dt = 0.02
            head, antennas, body = mixer.compose(
                step * dt, dt, step * dt, speaking=True, rms=1.0,
                face=(1.0, 1.0), gaze_gain=1.0)
            yaw, pitch = _yaw_pitch(head)
            self.assertLessEqual(abs(yaw), 6.0 + 1e-6)
            self.assertLessEqual(abs(pitch), 4.0 + 1e-6)
            self.assertLessEqual(math.dist(last, (yaw, pitch)), 12.0 * dt + 1e-6)
            last = (yaw, pitch)
            for antenna in antennas:
                self.assertLessEqual(abs(antenna), math.radians(120))
            self.assertLessEqual(abs(body), math.radians(4) + 1e-9)
            np.testing.assert_allclose(head[3], [0, 0, 0, 1], atol=1e-9)

    def test_dozing_lowers_head_and_antenna_versus_excited(self):
        calm, tired = Affect(doze_after=60), Affect(doze_after=60)
        calm.arousal, calm.valence = 1.0, 0.9
        tired.update(120)
        self.assertTrue(tired.dozing)
        calm_pitch = self._settle(self._mixer(calm))
        tired_pitch, tired_antennas = self._settle_pose(self._mixer(tired))
        self.assertGreater(tired_pitch, calm_pitch + 5.0)  # 打盹低头肉眼可见
        self.assertGreater(tired_pitch, 8.0)
        self.assertAlmostEqual(math.degrees(tired_antennas[0]), -35.0, delta=4.0)
        self.assertAlmostEqual(math.degrees(tired_antennas[1]), -35.0, delta=4.0)

    def _settle_pose(self, mixer):
        last = (0.0, (0.0, 0.0))
        for step in range(80):
            head, antennas, _body = mixer.compose(step * 0.02, 0.02, step * 0.02,
                                                  speaking=False, rms=0.0, face=None, gaze_gain=0.0)
            last = (_yaw_pitch(head)[1], tuple(antennas))
        return last

    def _settle(self, mixer):
        pitch = 0.0
        for step in range(80):
            head, _antennas, _body = mixer.compose(step * 0.02, 0.02, step * 0.02,
                                                   speaking=False, rms=0.0, face=None, gaze_gain=0.0)
            pitch = _yaw_pitch(head)[1]
        return pitch

    def test_life_layer_moves_without_any_input(self):
        mixer = self._mixer()
        poses = []
        for step in range(100):
            head, antennas, _body = mixer.compose(step * 0.02, 0.02, step * 0.02,
                                                  speaking=False, rms=0.0, face=None, gaze_gain=0.0)
            poses.append(_yaw_pitch(head) + tuple(antennas))
        self.assertTrue(any(abs(p[0]) + abs(p[1]) > 0.01 for p in poses))   # 呼吸/微扫
        self.assertTrue(any(abs(p[2]) + abs(p[3]) > 0.001 for p in poses))  # 天线轻抖

    def test_dozing_ignores_face_and_keeps_rate_limit(self):
        tired = Affect(doze_after=60)
        tired.update(120)
        self.assertTrue(tired.dozing)
        mixer = self._mixer(tired)
        last = (0.0, 0.0)
        for step in range(200):
            head, _a, _b = mixer.compose(step * 0.02, 0.02, step * 0.02, speaking=False,
                                        rms=0.0, face=(1.0, 1.0), gaze_gain=1.0)
            now = _yaw_pitch(head)
            self.assertLessEqual(math.dist(last, now), 12.0 * 0.02 + 1e-6)
            self.assertLessEqual(abs(now[0]), 6.0 + 1e-6)
            self.assertGreaterEqual(now[1], -1e-6)  # 不会因追脸抬头（pitch 正=低头）
            last = now
        self.assertGreater(last[1], 8.0)  # 最终确实低头

    def test_gaze_and_affect_compose_and_period_follows_hz(self):
        affect = Affect()
        mixer = self._mixer(affect)
        self.assertAlmostEqual(mixer.period, 0.02)
        mixer_hz = MotionMixer(IdleAnimation(Mock()), TalkingAnimation(), GazeController(6, 4),
                              GestureOverlay(), BodyCue(), HeadLimiter(), affect, hz=25)
        self.assertAlmostEqual(mixer_hz.period, 0.04)
        head, _a, _b = mixer.compose(0.0, 0.02, 0.0, speaking=False, rms=0.0,
                                    face=(1.0, 0.0), gaze_gain=1.0)
        yaw, _pitch = _yaw_pitch(head)
        self.assertGreater(yaw, 0.0)  # 人脸在右 → 正偏航


class PetLayerTest(unittest.TestCase):
    """WALL-E 宠物层：姿态注入、天线叠加、比对话态宽但仍有限幅。"""

    def _mixer(self):
        return MotionMixer(IdleAnimation(Mock()), TalkingAnimation(), GazeController(6, 4),
                           GestureOverlay(), BodyCue(), HeadLimiter(), Affect(), seed=3)

    def _settle(self, mixer, pet, steps=160):
        last = None
        for step in range(steps):
            last = mixer.compose(step * 0.02, 0.02, step * 0.02, speaking=False, rms=0.0,
                                 face=None, gaze_gain=0.0, pet=pet)
        return last

    def test_pet_pose_moves_head_and_antennas(self):
        mixer = self._mixer()
        _head, antennas, _body = self._settle(mixer, (math.radians(12), math.radians(10),
                                                      math.radians(10), math.radians(30),
                                                      math.radians(-30)))
        _yaw, pitch, roll = _pose_deg(_head)
        self.assertGreater(abs(roll), 5.0)
        self.assertGreater(abs(pitch), 5.0)
        self.assertGreater(abs(antennas[0] - antennas[1]), 0.3)

    def test_pet_pose_is_clamped_to_pet_caps(self):
        mixer = self._mixer()
        head, antennas, _body = self._settle(mixer, (math.radians(60), math.radians(60),
                                                     math.radians(60), math.radians(90),
                                                     math.radians(-90)))
        yaw, pitch, roll = _pose_deg(head)
        self.assertLessEqual(abs(pitch), 16.0 + 1e-6)
        self.assertLessEqual(abs(roll), 16.0 + 1e-6)
        self.assertLessEqual(abs(yaw), 14.0 + 1e-6)
        self.assertLessEqual(abs(pitch) + abs(roll), 24.0 + 1e-6)   # 联合包络
        self.assertLessEqual(abs(antennas[0]), math.degrees(1.2) + 1e-6)

    def test_no_pet_layer_leaves_conversation_caps(self):
        mixer = self._mixer()
        head, _antennas, _body = self._settle(mixer, None, steps=40)
        _yaw, pitch, _roll = _pose_deg(head)
        self.assertLessEqual(abs(pitch), 4.0 + 1e-6)


if __name__ == "__main__":
    unittest.main()
