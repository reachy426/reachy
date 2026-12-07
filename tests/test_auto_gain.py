"""输入侧慢速 AGC：-24dB 抬回目标电平、静音不放大、响信号不衰减。"""
import unittest

import numpy as np

from motion.auto_gain import MAX_GAIN, TARGET, AutoGain

RATE = 16000


def _frames(level: float, count: int = 120):
    rng = np.random.default_rng(1)
    for _ in range(count):
        yield (level * rng.standard_normal(480)).astype(np.float32)


class AutoGainTest(unittest.TestCase):
    def _run(self, level: float, count: int = 120) -> tuple[AutoGain, float]:
        gain = AutoGain()
        out = []
        for frame in _frames(level, count):
            boosted = gain.apply(frame)
            out.append(float(np.sqrt(np.mean(np.square(boosted)))))
        return gain, float(np.mean(out[-10:]))

    def test_low_level_is_boosted_to_target(self):
        # Spotify 30% 音量走 Process Tap ≈ rms 0.004（-48dBFS 量级）
        gain, rms = self._run(0.004)
        self.assertGreater(gain.gain, 4.0)
        self.assertLessEqual(gain.gain, MAX_GAIN)
        self.assertAlmostEqual(rms / TARGET, 1.0, delta=0.35)

    def test_loud_input_is_never_attenuated(self):
        gain, _rms = self._run(0.2)
        self.assertEqual(gain.gain, 1.0)

    def test_silence_gate_does_not_amplify_noise_floor(self):
        gain, rms = self._run(0.0005)
        self.assertEqual(gain.gain, 1.0)
        self.assertLess(rms, 0.001)

    def test_reset_restores_default_state(self):
        gain = AutoGain()
        list(_frames(0.004, 40)) and None
        for frame in _frames(0.004, 40):
            gain.apply(frame)
        self.assertGreater(gain.gain, 1.0)
        gain.reset()
        self.assertEqual((gain.gain, gain.frames), (1.0, 0))

    def test_gain_is_monotone_with_input_level(self):
        quiet, _ = self._run(0.004)
        louder, _ = self._run(0.02)
        self.assertGreater(quiet.gain, louder.gain)


if __name__ == "__main__":
    unittest.main()
