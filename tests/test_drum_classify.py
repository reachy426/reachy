"""L4 软证据分类：权重表映射、分数范围、低频/高频判定的方向性。"""
import unittest

from motion.drum_classify import (
    PARENT,
    WEIGHTS,
    classify,
    sensitivity,
    tom_side,
    weights_for,
)

SILENT = (0.0,) * 12


def _share(**bumps: float) -> tuple[float, ...]:
    values = [0.0] * 12
    from motion.spectral import IDX
    for name, value in bumps.items():
        values[IDX[name]] = value
    total = sum(values) or 1.0
    return tuple(v / total for v in values)


class WeightsTest(unittest.TestCase):
    def test_every_parent_has_weights(self):
        self.assertEqual(set(WEIGHTS), set(PARENT.values()))

    def test_preset_to_parent_mapping_matches_spec(self):
        self.assertEqual(weights_for("jazz").name, "acoustic")
        self.assertEqual(weights_for("indie").name, "rock")
        self.assertEqual(weights_for("house").name, "edm")
        self.assertEqual(weights_for("metal").name, "metal")
        self.assertEqual(weights_for("no-such-genre").name, "pop")

    def test_sensitivity_covers_all_bands(self):
        for name, weights in WEIGHTS.items():
            with self.subTest(profile=name):
                self.assertEqual(len(sensitivity(weights)), 12)

    def test_kick_weights_sum_to_one(self):
        for name, weights in WEIGHTS.items():
            with self.subTest(profile=name):
                self.assertAlmostEqual(sum(weights.kick), 1.0, places=6)
                self.assertAlmostEqual(sum(weights.snare), 1.0, places=6)


class ClassifyTest(unittest.TestCase):
    def test_scores_are_bounded(self):
        loud = (1.0,) * 12
        for share in (SILENT, (1 / 12,) * 12):
            scores = classify(loud, share, sfm_hi=0.6, decay_hi=1.0, profile=weights_for("pop"))
            for value in scores.as_dict().values():
                self.assertGreaterEqual(value, 0.0)
                self.assertLessEqual(value, 1.0)

    def test_low_energy_favours_kick(self):
        share = _share(sub=0.4, kick_body=0.4, drum_res=0.05)
        scores = classify((1.0,) * 12, share, sfm_hi=0.3, decay_hi=0.4,
                          profile=weights_for("pop"))
        self.assertGreater(scores.kick, scores.hat)
        self.assertGreater(scores.kick, scores.tom)

    def test_metal_energy_favours_hihat(self):
        share = _share(metallic=0.5, snare_snap=0.3, drum_res=0.1)
        scores = classify((1.0,) * 12, share, sfm_hi=0.7, decay_hi=0.4,
                          profile=weights_for("pop"))
        self.assertGreater(scores.hat, scores.kick)
        self.assertGreater(scores.hat, scores.tom)

    def test_crash_tail_and_harmonic_voice_are_penalised(self):
        share = _share(snare_body=0.35, snare_snap=0.25, mid_tom=0.15)
        tonal = classify((1.0,) * 12, share, sfm_hi=0.05, decay_hi=0.9,
                         profile=weights_for("pop"), sustain=(12.0,) * 12)
        noisy = classify((1.0,) * 12, share, sfm_hi=0.9, decay_hi=0.3,
                         profile=weights_for("pop"))
        self.assertLess(tonal.snare, noisy.snare)

    def test_template_bonus_only_adds(self):
        share = _share(kick_body=0.3)
        base = classify((1.0,) * 12, share, sfm_hi=0.4, decay_hi=0.5,
                        profile=weights_for("pop"))
        boosted = classify((1.0,) * 12, share, sfm_hi=0.4, decay_hi=0.5,
                           profile=weights_for("pop"), template_bonus={"kick": 0.2})
        self.assertGreaterEqual(boosted.kick, base.kick)


class TomSideTest(unittest.TestCase):
    def test_low_tom_right_high_tom_left(self):
        self.assertEqual(tom_side(0.4), 1.0)
        self.assertEqual(tom_side(-0.4), -1.0)


if __name__ == "__main__":
    unittest.main()
