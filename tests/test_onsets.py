"""L3 自适应门限与迟滞点火：Median+MAD、FIRE/REARM 顺序、BPM 联动死区。"""
import unittest

from motion.onsets import DEAD_FRACTION, FIRE, REARM, SPAN, BandOnsets, Trigger


class BandOnsetsTest(unittest.TestCase):
    def test_cold_start_stays_silent(self):
        bands = BandOnsets()
        for _ in range(11):
            self.assertEqual(max(bands.strengths((1.0,) * 12, (2.2,) * 12)), 0.0)

    def test_pulse_saturates_steady_noise_does_not(self):
        bands = BandOnsets()
        for _ in range(40):
            bands.strengths((0.05,) * 12, (2.2,) * 12)
        self.assertEqual(max(bands.strengths((2.0,) * 12, (2.2,) * 12)), 1.0)
        for _ in range(40):
            steady = bands.strengths((0.05,) * 12, (2.2,) * 12)
        self.assertLess(max(steady), 0.1)

    def test_normalisation_is_bounded(self):
        bands = BandOnsets()
        for value in (0.0, 0.5, 5.0, 500.0):
            out = bands.strengths((value,) * 12, (2.0,) * 12)
            for item in out:
                self.assertGreaterEqual(item, 0.0)
                self.assertLessEqual(item, 1.0)
        self.assertGreater(SPAN, 0.0)


class TriggerTest(unittest.TestCase):
    def test_rearm_is_stricter_than_fire(self):
        self.assertLess(REARM, FIRE)

    def test_one_fire_per_pulse(self):
        trig = Trigger(0.05)
        fired = [trig.update(score, i * 0.01) for i, score in
                 enumerate((0.4, 0.8, 0.9, 0.7, 0.5, 0.3, 0.3))]
        self.assertEqual(len([v for v in fired if v > 0]), 1)
        self.assertGreaterEqual(max(fired), FIRE)

    def test_requires_rearm_before_second_fire(self):
        trig = Trigger(0.02)
        for score in (0.4, 0.9, 0.5):
            trig.update(score, 0.0)
        # 未回落到 REARM 以下，即使又冲高也不点火
        self.assertEqual(trig.update(0.9, 1.0), 0.0)
        trig.update(REARM / 2, 1.1)
        for score in (0.4, 0.9, 0.5):
            out = trig.update(score, 1.2)
        self.assertGreater(out, 0.0)

    def test_dead_time_shrinks_with_bpm_and_never_exceeds_base(self):
        trig = Trigger(0.06)
        self.assertLessEqual(trig.dead_time(240), trig.base_dead)
        self.assertLess(trig.dead_time(240), trig.dead_time(60))
        self.assertLessEqual(trig.dead_time(40), DEAD_FRACTION * 60 / 40 / 4 + 1e-9)


if __name__ == "__main__":
    unittest.main()
