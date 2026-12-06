"""四频段鼓组：纯音脉冲分离、军鼓冷却、踩镲天线、颈差 ≤60°。"""
import math
import unittest

import numpy as np

from motion.audio_dsp import AudioDsp
from motion.groove import Groove
from music.presets import clamp_neck, get

RATE = 16000
PULSES = {"kick": 90.0, "tom": 220.0, "snare": 3000.0, "hihat": 6500.0}


def _tone(hz: float, n: int = 480, amp: float = 0.55) -> np.ndarray:
    t = np.arange(n) / RATE
    return (amp * np.sin(2 * np.pi * hz * t) * np.exp(-t * 18)).astype(np.float32)


def _quiet() -> np.ndarray:
    return np.zeros(480, dtype=np.float32)


def _burst(dsp: AudioDsp, hz: float, now: float) -> object:
    feat = None
    wave = _tone(hz, 480 * 4)
    for i in range(4):
        feat = dsp.feed(wave[i * 480:(i + 1) * 480], now)
        now += 0.03
    return feat


class BandSplitTest(unittest.TestCase):
    def test_pulses_stay_in_their_band(self):
        names = ("kick", "tom", "snare", "hat")
        keys = {"kick": "kick", "tom": "tom", "snare": "snare", "hihat": "hat"}
        now = 0.0
        for label, hz in PULSES.items():
            dsp = AudioDsp()
            for _ in range(24):
                dsp.feed(_quiet(), now)
                now += 0.03
            feat = _burst(dsp, hz, now)
            now += 0.5
            target = keys[label]
            self.assertGreater(getattr(feat, target), 0.3, label)
            for other in names:
                if other == target:
                    continue
                self.assertLess(getattr(feat, other), 0.2, f"{label}->{other}")


class GrooveMapTest(unittest.TestCase):
    def _groove(self) -> Groove:
        groove = Groove()
        groove.active = True
        groove.locked = True
        groove.bpm = 120.0
        groove.tension = 1.2
        return groove

    def test_snare_cooldown_and_hat_antennas(self):
        groove = self._groove()
        style = get("funk")
        first = groove.pose_at(0.0, _feat(snare=1.0), style)
        blocked = groove.pose_at(1.0, _feat(snare=1.0, seq=2), style)
        again = groove.pose_at(1.8, _feat(snare=1.0, seq=3), style)
        self.assertGreater(abs(first[1]), math.radians(2))
        self.assertAlmostEqual(blocked[1] - groove.pose_at(1.0, _feat(seq=4), style)[1], 0.0, places=5)
        self.assertGreater(abs(again[1]), math.radians(2))
        hat = groove.pose_at(3.0, _feat(hat=1.0, seq=5), style)
        quiet = groove.pose_at(3.0, _feat(seq=6), style)
        self.assertGreater(abs((hat[3] - quiet[3]) - (hat[4] - quiet[4])), math.radians(1))

    def test_tom_tilts_and_neck_stays_inside_60(self):
        groove = self._groove()
        style = get("funk")
        base = groove.pose_at(0.2, _feat(seq=1), style)
        tilted = groove.pose_at(0.2, _feat(tom=1.0, seq=2), style)
        self.assertGreater(abs(tilted[2] - base[2]), math.radians(2))
        groove._body_at = 0.2
        body = groove.body_offset(0.25, style)
        yaw, body = clamp_neck(tilted[1], body)
        self.assertLessEqual(abs(math.degrees(yaw) - math.degrees(body)), 60.0)


def _feat(*, seq=1, snare=0.0, kick=0.0, hat=0.0, tom=0.0):
    from motion.audio_dsp import Features
    return Features(seq, 0.2, 0.0, 1.2, False, snare, kick, hat, tom)


if __name__ == "__main__":
    unittest.main()
