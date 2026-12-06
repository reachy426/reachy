"""L4 软证据分类 v2：组间能量比判身份、起音形状门、模板加分、分数有界。"""
import unittest

from motion.drum_classify import (
    PARENT,
    WEIGHTS,
    classify,
    sensitivity,
    tom_side,
    weights_for,
)

NONE = (0.0,) * 12


def _energy(**bumps: float) -> tuple[float, ...]:
    from motion.spectral import IDX

    values = [0.0] * 12
    for name, value in bumps.items():
        values[IDX[name]] = value
    return tuple(values)


def _score(energy, *, strengths=(1.0,) * 12, sfm_hi=0.5, sfm_low=0.3, **kwargs):
    return classify(strengths, NONE, sfm_hi=sfm_hi, decay_hi=0.4,
                    profile=weights_for("pop"), sfm_low=sfm_low, energy=energy, **kwargs)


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
        for energy in (NONE, _energy(sub=1.0, kick_body=2.0)):
            for value in _score(energy).as_dict().values():
                self.assertGreaterEqual(value, 0.0)
                self.assertLessEqual(value, 1.0)

    def test_low_energy_favours_kick(self):
        kick = _energy(sub=3.0, kick_body=6.0, low_tom=1.0, snare_body=1.0)
        scores = _score(kick)
        self.assertGreater(scores.kick, scores.snare)
        self.assertGreater(scores.kick, scores.tom)

    def test_metal_energy_favours_hihat(self):
        hat = _energy(sub=0.2, kick_body=0.4, snare_body=1.0, metallic=3.0, snare_snap=2.0)
        scores = _score(hat)
        self.assertGreater(scores.hat, scores.kick)
        self.assertGreater(scores.hat, scores.snare)

    def test_tom_energy_favours_tom_and_kick_suppresses_it(self):
        tom = _energy(sub=0.3, kick_body=1.0, low_tom=3.0, mid_tom=4.0, snare_body=1.2)
        self.assertGreater(_score(tom).tom, 0.35)
        suppressed = _score(tom, tom_suppress=1.0)
        self.assertLess(suppressed.tom, _score(tom).tom)

    def test_tonal_snare_is_penalised(self):
        snare = _energy(sub=0.3, kick_body=1.0, snare_body=3.0, low_tom=2.0,
                        snare_snap=3.0, metallic=2.0)
        noisy = _score(snare, sfm_hi=0.8, sfm_low=0.7)
        tonal = _score(snare, sfm_hi=0.05, sfm_low=0.7)
        self.assertLess(tonal.snare, noisy.snare)

    def test_no_onsets_means_no_score(self):
        snare = _energy(sub=0.3, kick_body=1.0, snare_body=3.0, snare_snap=3.0)
        self.assertEqual(_score(snare, strengths=NONE).as_dict(), {
            "kick": 0.0, "snare": 0.0, "tom": 0.0, "hat": 0.0})

    def test_template_bonus_only_adds(self):
        kick = _energy(sub=2.0, kick_body=4.0)
        base = _score(kick)
        boosted = _score(kick, template_bonus={"kick": 0.2})
        self.assertGreaterEqual(boosted.kick, base.kick)


class TomSideTest(unittest.TestCase):
    def test_low_tom_right_high_tom_left(self):
        self.assertEqual(tom_side(0.4), 1.0)
        self.assertEqual(tom_side(-0.4), -1.0)


if __name__ == "__main__":
    unittest.main()
