"""L4 软证据分类 v4：起音帧能量增量占比判身份、dB 存在性门、模板加分。"""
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


def _delta(**bumps: float) -> tuple[float, ...]:
    from motion.spectral import IDX

    values = [0.0] * 12
    for name, value in bumps.items():
        values[IDX[name]] = value
    return tuple(values)


def _score(db, delta=ZERO, *, strengths=(1.0,) * 12, sfm_hi=0.6, **kwargs):
    return classify(strengths, ZERO, sfm_hi=sfm_hi, decay_hi=0.4,
                    profile=weights_for("pop"), sfm_low=0.5, sustain=db,
                    delta=delta, **kwargs)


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

    def test_kick_needs_low_end_onset_increment(self):
        db = _db(sub=8, kick_body=8)
        kick = _delta(sub=3.0, kick_body=6.0, low_tom=1.0, snare_body=1.0)
        self.assertGreater(_score(db, kick).kick, 0.9)
        quiet = _delta(snare_body=3.0, metallic=4.0)
        self.assertLess(_score(db, quiet).kick, 0.2)

    def test_hihat_needs_metal_without_low_end(self):
        db = _db(metallic=8, snare_snap=7)
        hat = _delta(metallic=4.0, snare_snap=3.0)
        self.assertGreater(_score(db, hat).hat, 0.5)
        kick = _delta(sub=4.0, kick_body=6.0, metallic=2.0)
        self.assertLess(_score(db, kick).hat, 0.5)

    def test_snare_needs_body_and_snap(self):
        db = _db(snare_body=6, metallic=8, snare_snap=8)
        snare = _delta(snare_body=3.0, snare_snap=3.5, metallic=1.0)
        self.assertGreater(_score(db, snare).snare, 0.5)
        pure_hat = _delta(metallic=5.0, snare_snap=4.0)
        scores = _score(db, pure_hat)
        self.assertGreater(scores.hat, scores.snare)   # 纯镲片帧踩镲必须更像

    def test_tom_needs_low_mid_resonance_and_weak_metal(self):
        db = _db(low_tom=8, mid_tom=9, snare_body=7, metallic=3)
        tom = _delta(low_tom=4.0, mid_tom=5.0, snare_body=1.0)
        self.assertGreater(_score(db, tom).tom, 0.5)
        suppressed = _score(db, tom, tom_suppress=1.0)
        self.assertLess(suppressed.tom, _score(db, tom).tom)

    def test_no_onsets_means_no_score(self):
        snare = _db(snare_body=8, metallic=12)
        self.assertEqual(_score(snare, ZERO, strengths=ZERO).as_dict(),
                         {"kick": 0.0, "snare": 0.0, "tom": 0.0, "hat": 0.0})

    def test_template_bonus_only_adds(self):
        db = _db(sub=8, kick_body=8)
        kick = _delta(sub=3.0, kick_body=6.0)
        boosted = _score(db, kick, template_bonus={"kick": 0.2})
        self.assertGreaterEqual(boosted.kick, _score(db, kick).kick)


class TomSideTest(unittest.TestCase):
    def test_low_tom_right_high_tom_left(self):
        self.assertEqual(tom_side(0.4), 1.0)
        self.assertEqual(tom_side(-0.4), -1.0)


if __name__ == "__main__":
    unittest.main()
