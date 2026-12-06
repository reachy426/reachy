"""L4 多标签分类：逐频段独立起音强度 + 原始通量地板 + 跨件侧抑制。"""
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


def _vec(**bumps: float) -> tuple[float, ...]:
    from motion.spectral import IDX

    values = [0.0] * 12
    for name, value in bumps.items():
        values[IDX[name]] = value
    return tuple(values)


def _score(*, strengths=None, flux=None, db=None, **kwargs):
    return classify(strengths or ZERO, ZERO, sfm_hi=kwargs.pop("sfm_hi", 0.6),
                    decay_hi=0.4, profile=weights_for("pop"), sfm_low=0.5,
                    sustain=db or _vec(), flux=flux or _vec(), **kwargs)


class WeightsTest(unittest.TestCase):
    def test_every_parent_has_weights(self):
        self.assertEqual(set(WEIGHTS), set(PARENT.values()))

    def test_preset_mapping(self):
        self.assertEqual(weights_for("jazz").name, "acoustic")
        self.assertEqual(weights_for("indie").name, "rock")
        self.assertEqual(weights_for("house").name, "edm")
        self.assertEqual(weights_for("no-such").name, "pop")

    def test_sensitivity_covers_all_bands(self):
        for weights in WEIGHTS.values():
            self.assertEqual(len(sensitivity(weights)), 12)


class ClassifyTest(unittest.TestCase):
    def test_scores_are_bounded(self):
        for strengths in (ZERO, (1.0,) * 12):
            for value in _score(strengths=strengths, flux=(1.0,) * 12).as_dict().values():
                self.assertGreaterEqual(value, 0.0)
                self.assertLessEqual(value, 1.0)

    def test_quiet_band_mad_spike_needs_absolute_flux(self):
        # 静音频段 MAD 归一化会给出 1.0，但原始通量极低 → 不该点火
        quiet = _score(strengths=(1.0,) * 12, flux=_vec(sub=0.05, kick_body=0.05))
        self.assertLess(quiet.kick, 0.2)
        loud = _score(strengths=(1.0,) * 12, flux=_vec(sub=1.0, kick_body=1.2))
        self.assertGreater(loud.kick, 0.8)

    def test_snare_needs_body_and_snap(self):
        snare = _score(strengths=_vec(snare_body=1.0, snare_snap=1.0),
                       flux=_vec(snare_body=1.0, snare_snap=1.0))
        self.assertGreater(snare.snare, 0.5)
        kickish = _score(strengths=_vec(sub=1.0, kick_body=1.0),
                         flux=_vec(sub=1.0, kick_body=1.0))
        self.assertLess(kickish.snare, 0.3)

    def test_hihat_is_metal_driven(self):
        hat = _score(strengths=_vec(metallic=1.0, snare_snap=0.8),
                     flux=_vec(metallic=0.8, snare_snap=0.6))
        self.assertGreater(hat.hat, 0.5)

    def test_tom_is_side_suppressed_by_kick(self):
        tom = _score(strengths=_vec(low_tom=1.0, mid_tom=1.0),
                     flux=_vec(low_tom=1.0, mid_tom=1.0))
        self.assertGreater(tom.tom, 0.4)
        suppressed = _score(strengths=_vec(low_tom=1.0, mid_tom=1.0),
                            flux=_vec(low_tom=1.0, mid_tom=1.0), tom_suppress=1.0)
        self.assertLess(suppressed.tom, tom.tom)

    def test_no_strength_means_no_score(self):
        self.assertEqual(_score(strengths=ZERO, flux=(1.0,) * 12).as_dict(),
                         {"kick": 0.0, "snare": 0.0, "tom": 0.0, "hat": 0.0})

    def test_template_bonus_only_adds(self):
        kwargs = {"strengths": _vec(sub=1.0, kick_body=1.0),
                  "flux": _vec(sub=1.0, kick_body=1.0)}
        base = _score(**kwargs)
        boosted = _score(**kwargs, template_bonus={"kick": 0.2})
        self.assertGreaterEqual(boosted.kick, base.kick)


class TomSideTest(unittest.TestCase):
    def test_low_tom_right_high_tom_left(self):
        self.assertEqual(tom_side(0.4), 1.0)
        self.assertEqual(tom_side(-0.4), -1.0)


if __name__ == "__main__":
    unittest.main()
