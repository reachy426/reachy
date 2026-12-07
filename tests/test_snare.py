"""底鼓/军鼓瞬态：DSP 提取、大动作触发、折射冷却与安全钳位。"""
import math
import unittest
from unittest import mock

import numpy as np

from motion.audio_dsp import AudioDsp, Features
from motion.groove import Groove
from music.presets import get

RATE = 16000


def _hybrid(parts, n: int) -> np.ndarray:
    t = np.arange(n) / RATE
    out = np.zeros(n)
    for hz, amp, decay in parts:
        out += amp * np.sin(2 * np.pi * hz * t) * np.exp(-t * decay)
    return out.astype(np.float32)


def _band_noise(lo: float, hi: float, n: int, seed: int = 3) -> np.ndarray:
    rng = np.random.default_rng(seed)
    spec = np.fft.rfft(rng.standard_normal(n))
    freq = np.fft.rfftfreq(n, 1 / RATE)
    spec[(freq < lo) | (freq > hi)] = 0.0
    wave = np.fft.irfft(spec, n)
    wave /= max(1e-12, float(np.max(np.abs(wave))))
    return (0.30 * wave * np.exp(-np.arange(n) / RATE * 55)).astype(np.float32)


def _kick(n: int = 480) -> np.ndarray:
    """底鼓：90Hz 基频 + 2.5kHz 锤头击皮，缺锤头不算底鼓。"""
    return _hybrid([(90, 0.6, 25), (2500, 0.25, 90)], n)


def _snare(n: int = 480) -> np.ndarray:
    """军鼓：200Hz 鼓腔 + 2.2–4.8kHz 宽带响弦。"""
    return (_band_noise(2200, 4800, n) + _hybrid([(200, 0.22, 25)], n)).astype(np.float32)


def _frame(kind: str) -> np.ndarray:
    t = np.arange(480) / RATE
    if kind == "kick":
        return _kick()
    if kind == "snare":
        return _snare()
    if kind == "sustain":
        return (0.25 * np.sin(2 * np.pi * 3000 * t)).astype(np.float32)
    return (0.01 * np.sin(2 * np.pi * 300 * t)).astype(np.float32)


def _peak(best, feat):
    """单帧脉冲点火：逐通道取一段内的最大值。"""
    if best is None:
        return feat
    return Features(feat.seq, feat.level, feat.low_flux, feat.tension, feat.paused,
                    max(best.snare, feat.snare), max(best.kick, feat.kick),
                    max(best.hat, feat.hat), max(best.tom, feat.tom))


def _locked() -> Groove:
    groove = Groove()
    groove.active = True
    groove.locked = True
    groove.bpm = 120.0
    groove.tension = 1.2
    return groove


class FeatureTest(unittest.TestCase):
    def _burst(self, kind: str, frames: int = 4):
        """连续衰减的打击声，跨多帧（真实鼓点不会只占一帧）。"""
        n = 480 * frames
        return _kick(n) if kind == "kick" else _snare(n)

    def test_kick_and_snare_bursts_differ(self):
        dsp = AudioDsp(engine="legacy")
        now = 0.0
        for _ in range(30):
            dsp.feed(_frame("quiet"), now)
            now += 0.03
        kick = None
        burst = self._burst("kick")
        for i in range(4):
            kick = _peak(kick, dsp.feed(burst[i * 480:(i + 1) * 480], now))
            now += 0.03
        now += 0.4
        for _ in range(12):
            dsp.feed(_frame("quiet"), now)
            now += 0.03
        snare = None
        burst = self._burst("snare")
        for i in range(4):
            snare = _peak(snare, dsp.feed(burst[i * 480:(i + 1) * 480], now))
            now += 0.03
        self.assertGreater(kick.kick, 0.3)
        self.assertGreater(snare.snare, 0.3)
        self.assertGreater(snare.snare, snare.kick)  # 高频突刺不落到底鼓通路
        self.assertLess(kick.snare, 0.35)            # 底鼓click不冒充军鼓

    def test_voice_does_not_register_as_snare(self):
        dsp = AudioDsp(engine="legacy")
        now = 0.0
        last = None
        for _ in range(40):
            tone = (0.25 * np.sin(2 * np.pi * 260 * (np.arange(480) + now * RATE) / RATE)).astype(np.float32)
            last = dsp.feed(tone, now)
            now += 0.03
        self.assertLess(last.snare, 0.3)
        self.assertLess(last.kick, 0.3)

    def test_sustained_noise_does_not_read_as_hits(self):
        dsp = AudioDsp(engine="legacy")
        now = 0.0
        last = None
        for _ in range(150):
            last = dsp.feed(_frame("sustain"), now)
            now += 0.03
        self.assertIsNotNone(last)
        self.assertLess(last.snare, 0.2)
        self.assertLess(last.kick, 0.2)


class DanceAccentTest(unittest.TestCase):
    def _pose(self, groove, t, kick=0.0, snare=0.0):
        style = get("funk")
        loud = groove.pose_at(t, Features(1, 0.2, 0.9, 1.2, False, snare, kick), style)
        quiet = groove.pose_at(t, Features(2, 0.2, 0.9, 1.2, False, 0.0, 0.0), style)
        return (loud[0] - quiet[0], loud[1] - quiet[1],
                loud[2] - quiet[2], loud[3] - quiet[3], loud)

    def test_kick_is_a_big_pitch_and_antenna_hit(self):
        groove = _locked()
        pitch, _yaw, _roll, antenna, _pose = self._pose(groove, 0.0, kick=1.0)
        self.assertGreater(abs(pitch), math.radians(3.0))
        self.assertGreater(abs(antenna), math.radians(3.0))
        self.assertGreater(abs(groove.body_offset(0.05, get("funk"))), 0.0)

    def test_snare_is_lateral_not_pitch(self):
        groove = _locked()
        pitch, yaw, roll, antenna, _pose = self._pose(groove, 0.0, snare=1.0)
        self.assertGreater(abs(roll), math.radians(3.0))
        self.assertGreater(abs(yaw), math.radians(2.0))
        self.assertGreater(abs(antenna), math.radians(2.0))
        self.assertLess(abs(pitch), math.radians(1.0))

    def test_refractory_blocks_double_hit_then_allows_again(self):
        groove = _locked()
        first, _, _, _, _ = self._pose(groove, 0.0, kick=1.0)
        blocked, _, _, _, _ = self._pose(groove, 0.1, kick=1.0)
        again, _, _, _, _ = self._pose(groove, 0.3, kick=1.0)
        self.assertGreater(abs(first), 0.0)
        self.assertAlmostEqual(blocked, 0.0, places=6)
        self.assertGreater(abs(again), 0.0)

    def test_disabled_switch_removes_hits(self):
        from dataclasses import replace

        from config import config

        groove = _locked()
        with mock.patch("motion.groove.config",
                                 replace(config, music_snare_accent_enabled=False)):
            accent = self._pose(groove, 0.0, kick=1.0, snare=1.0)
        self.assertAlmostEqual(accent[0], 0.0, places=6)

    def test_caps_and_idle_guard(self):
        groove = _locked()
        _p, _y, _r, _a, pose = self._pose(groove, 0.0, kick=1.0, snare=1.0)
        self.assertLessEqual(abs(pose[0]), math.radians(20) + 1e-9)
        self.assertLessEqual(abs(pose[2]), math.radians(15) + 1e-9)
        self.assertLessEqual(abs(pose[3]), math.radians(35) + 1e-9)
        idle = Groove()
        self.assertEqual(idle.pose_at(0.0, Features(1, 0.2, 0.9, 1.0, False, 1.0, 1.0)),
                         (0.0, 0.0, 0.0, 0.0, 0.0))
        self.assertEqual(idle.body_offset(0.0, get("funk")), 0.0)


if __name__ == "__main__":
    unittest.main()
