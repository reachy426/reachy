"""L6 打击动作：幅度、BPM 自适应 release、军鼓微点缀、tom 方向、机身跟随。"""
import math
import unittest
from dataclasses import dataclass

from motion.hit_motion import AMP, SNARE_COOLDOWN, HitMotion


@dataclass
class _F:
    kick: float = 0.0
    snare: float = 0.0
    tom: float = 0.0
    hat: float = 0.0


def _peak(hit: HitMotion, at: float = 0.03):
    return [math.degrees(v) for v in hit.pose(at)]


class EnvelopeTest(unittest.TestCase):
    def test_kick_peaks_near_its_reference_amplitude(self):
        hit = HitMotion()
        hit.note(_F(kick=1.0), 0.0, bpm=120)
        pitch = max(_peak(hit, at)[0] for at in (0.01, 0.02, 0.025, 0.03))
        self.assertGreater(pitch, AMP["kick"][0] * 0.8)
        self.assertLessEqual(pitch, AMP["kick"][0] * 1.05)

    def test_velocity_scales_motion(self):
        loud, soft = HitMotion(), HitMotion()
        loud.note(_F(kick=1.0), 0.0, bpm=120)
        soft.note(_F(kick=0.4), 0.0, bpm=120)
        self.assertGreater(_peak(loud)[0], _peak(soft)[0] * 2)

    def test_release_shrinks_with_tempo(self):
        slow, fast = HitMotion(), HitMotion()
        slow.note(_F(snare=1.0), 0.0, bpm=70)
        fast.note(_F(snare=1.0), 0.0, bpm=160)
        self.assertGreater(abs(_peak(slow, 0.17)[2]), abs(_peak(fast, 0.17)[2]))

    def test_pose_returns_to_zero(self):
        hit = HitMotion()
        hit.note(_F(kick=1.0, snare=1.0), 0.0, bpm=120)
        self.assertEqual(_peak(hit, 5.0), [0.0] * 5)


class ChannelTest(unittest.TestCase):
    def test_hat_moves_antennas_only(self):
        hit = HitMotion()
        hit.note(_F(hat=1.0), 0.0, bpm=120)
        pose = hit.pose(0.01)
        self.assertEqual((pose[0], pose[1], pose[2]), (0.0, 0.0, 0.0))
        self.assertGreater(abs(pose[3]), 0.0)
        self.assertAlmostEqual(pose[3], pose[4])

    def test_tom_direction_follows_side(self):
        low, high = HitMotion(), HitMotion()
        low.note(_F(tom=1.0), 0.0, bpm=120, tom_bias=0.6)
        high.note(_F(tom=1.0), 0.0, bpm=120, tom_bias=-0.6)
        self.assertGreater(low.pose(0.01)[2], 0.0)
        self.assertLess(high.pose(0.01)[2], 0.0)

    def test_snare_inside_cooldown_is_a_micro_accent(self):
        big, micro = HitMotion(), HitMotion()
        big.note(_F(snare=1.0), 0.0, bpm=120)
        micro.note(_F(snare=1.0), 0.0, bpm=120)
        micro.note(_F(snare=1.0), SNARE_COOLDOWN / 3, bpm=120)
        self.assertLess(abs(micro.pose(SNARE_COOLDOWN / 3 + 0.01)[2]),
                        abs(big.pose(0.01)[2]))

    def test_body_follows_kick_and_decays(self):
        hit = HitMotion()
        hit.note(_F(kick=1.0), 0.0, bpm=120)
        self.assertNotEqual(hit.body(0.02), 0.0)
        self.assertEqual(hit.body(0.5), 0.0)


if __name__ == "__main__":
    unittest.main()
