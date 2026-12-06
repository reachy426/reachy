"""L4 软证据分类 v3：频段 dB 余量判身份、起音形状门、模板加分、分数有界。"""
import unittest

from motion.drum_classify import (
    PARENT,
    WEIGHTS,
    classify,
    sensitivity,
    tom_side,
    weights_for,
)

ZERO = (0.0,) * 12


def _db(**bumps: float) -> tuple[float, ...]:
    from motion.spectral import IDX

    values = [0.0] * 12
    for name, value in bumps.items():
        values[IDX[name]] = value
    return tuple(values)


def _score(db, *, strengths=(1.0,) * 12, sfm_hi=0.6, **kwargs):
    return classify(strengths, ZERO, sfm_hi=sfm_hi, decay_hi=0.4,
                    profile=weights_for("pop"), sfm_low=0.5, sustain=db, **kwargs)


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
        for weights in WEIGHTS.values():
            self.assertEqual(len(sensitivity(weights)), 12)

    def test_weights_are_normalised(self):
        for weights in WEIGHTS.values():
            self.assertAlmostEqual(sum(weights.kick), 1.0, places=6)
            self.assertAlmostEqual(sum(weights.snare), 1.0, places=6)


class ClassifyTest(unittest.TestCase):
    def test_scores_are_bounded(self):
        for db in (ZERO, _db(sub=12, kick_body=14)):
            for value in _score(db).as_dict().values():
                self.assertGreaterEqual(value, 0.0)
                self.assertLessEqual(value, 1.0)

    def test_kick_needs_strong_low_end(self):
        kick = _db(sub=15, kick_body=15, low_tom=13, snare_body=9)
        scores = _score(kick)
        self.assertGreater(scores.kick, 0.9)
        quiet = _db(snare_body=7.5, metallic=12)
        self.assertLess(_score(quiet).kick, 0.2)

    def test_hihat_needs_metal_without_low_end(self):
        hat = _db(metallic=12, snare_snap=11, snare_body=5, kick_body=1, sub=0)
        scores = _score(hat)
        self.assertGreater(scores.hat, 0.5)
        kick_click = _db(metallic=10, kick_body=15, sub=15)
        self.assertEqual(_score(kick_click).hat, 0.0)

    def test_snare_needs_body_and_snap(self):
        snare = _db(snare_body=8, metallic=12, snare_snap=13, kick_body=3)
        self.assertGreater(_score(snare).snare, 0.9)
        pure_hat = _db(snare_body=5, metallic=12, snare_snap=11, kick_body=1)
        self.assertLess(_score(pure_hat).snare, 0.5)

    def test_tom_needs_low_mid_resonance_and_weak_metal(self):
        tom = _db(low_tom=12, mid_tom=14, snare_body=13, metallic=7, kick_body=10)
        self.assertGreater(_score(tom).tom, 0.5)
        suppressed = _score(tom, tom_suppress=1.0)
        self.assertLess(suppressed.tom, _score(tom).tom)

    def test_no_onsets_means_no_score(self):
        snare = _db(snare_body=8, metallic=12)
        self.assertEqual(_score(snare, strengths=ZERO).as_dict(),
                         {"kick": 0.0, "snare": 0.0, "tom": 0.0, "hat": 0.0})

    def test_template_bonus_only_adds(self):
        kick = _db(sub=14, kick_body=14)
        boosted = _score(kick, template_bonus={"kick": 0.2})
        self.assertGreaterEqual(boosted.kick, _score(kick).kick)


class TomSideTest(unittest.TestCase):
    def test_low_tom_right_high_tom_left(self):
        self.assertEqual(tom_side(0.4), 1.0)
        self.assertEqual(tom_side(-0.4), -1.0)


if __name__ == "__main__":
    unittest.main()
