"""L1/L2 多分辨率 STFT：12 维频段、PSD 占比、16k/48k 自适应。"""
import math
import unittest

import numpy as np

from motion.spectral import BANDS, IDX, N_BANDS, SpectralBank


def _tone(hz: float, rate: int = 16000, n: int = 480) -> np.ndarray:
    t = np.arange(n) / rate
    return (0.5 * np.sin(2 * math.pi * hz * t)).astype(np.float32)


class BandTableTest(unittest.TestCase):
    def test_twelve_bands_in_spec_order(self):
        self.assertEqual(N_BANDS, 12)
        self.assertEqual([b[0] for b in BANDS],
                         ["sub", "kick_body", "low_tom", "mid_tom", "high_tom",
                          "snare_body", "drum_res", "attack_mid", "kick_click",
                          "snare_snap", "metallic", "high_air"])
        self.assertEqual(IDX["metallic"], 10)

    def test_bands_are_ordered_ascending(self):
        for name, lo, hi, _long in BANDS:
            with self.subTest(band=name):
                self.assertLess(lo, hi)


class ShareTest(unittest.TestCase):
    def test_share_is_normalised_and_level_independent(self):
        bank = SpectralBank(16000)
        for _ in range(20):
            bank.update(np.zeros(480, np.float32))
        quiet = bank.update(_tone(100) * 0.1)
        loud = bank.update(_tone(100) * 1.0)
        self.assertAlmostEqual(sum(quiet.share), 1.0, places=6)
        self.assertAlmostEqual(sum(loud.share), 1.0, places=6)
        self.assertGreater(quiet.share[IDX["kick_body"]], 0.2)
        self.assertAlmostEqual(quiet.share[IDX["kick_body"]],
                               loud.share[IDX["kick_body"]], places=3)

    def test_low_tone_puts_energy_in_low_bands(self):
        bank = SpectralBank(16000)
        for _ in range(10):
            bank.update(np.zeros(480, np.float32))
        frame = bank.update(_tone(70))
        low = frame.share[IDX["sub"]] + frame.share[IDX["kick_body"]]
        high = frame.share[IDX["metallic"]] + frame.share[IDX["snare_snap"]]
        self.assertGreater(low, 10 * max(high, 1e-6))

    def test_high_air_only_exists_at_wide_rates(self):
        narrow, wide = SpectralBank(16000), SpectralBank(48000)
        for bank in (narrow, wide):
            for _ in range(6):
                bank.update(np.zeros(bank.hop * 3, np.float32))
        tone48 = _tone(12000, 48000, 480)
        tol_air = narrow.update(_tone(6000, 16000, 480)).share[IDX["high_air"]]
        wide_air = wide.update(tone48).share[IDX["high_air"]]
        self.assertEqual(tol_air, 0.0)
        self.assertGreater(wide_air, 0.0)


class AuxiliaryTest(unittest.TestCase):
    def test_noise_is_flatter_than_tone(self):
        bank = SpectralBank(16000)
        rng = np.random.default_rng(3)
        for _ in range(8):
            bank.update(np.zeros(480, np.float32))
        noisy = bank.update((0.3 * rng.standard_normal(480)).astype(np.float32))
        tonal = bank.update(_tone(200))
        self.assertGreater(noisy.sfm_hi, tonal.sfm_hi)

    def test_tom_bias_follows_low_vs_high_tom(self):
        bank = SpectralBank(16000)
        for _ in range(8):
            bank.update(np.zeros(480, np.float32))
        self.assertGreater(bank.update(_tone(110)).tom_bias, 0.2)
        self.assertLess(bank.update(_tone(400)).tom_bias, -0.2)


if __name__ == "__main__":
    unittest.main()
