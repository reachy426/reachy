"""独立采音：重采样正确性与设备缺省时的降级。"""
import unittest

import numpy as np

from music.capture import ExternalCapture, resample_16k


class ResampleTest(unittest.TestCase):
    def test_44100_to_16000_length_and_shape(self):
        t = np.arange(44100) / 44100
        tone = np.sin(2 * np.pi * 440 * t).astype(np.float32)
        out = resample_16k(tone, 44100)
        self.assertAlmostEqual(out.size, 16000, delta=2)
        self.assertLess(float(np.max(np.abs(out))), 1.01)
        peak = int(np.argmax(np.abs(out)))
        self.assertGreater(abs(float(out[peak])), 0.9)  # 波形保真

    def test_16k_is_identity(self):
        data = np.linspace(-1, 1, 480, dtype=np.float32)
        np.testing.assert_array_equal(resample_16k(data, 16000), data)

    def test_missing_device_degrades(self):
        capture = ExternalCapture("NoSuchDevice", dsp=None)
        self.assertFalse(capture.start())
        capture.stop()


if __name__ == "__main__":
    unittest.main()
