"""军鼓瞬态：DSP 提取、冷却门控、禁用配置与安全钳位。"""
import math
import unittest
from dataclasses import replace
from unittest.mock import patch

import numpy as np

from config import config
from motion.audio_dsp import AudioDsp, Features
from motion.groove import Groove
from music.presets import get

RATE = 16000


def _frame(kind: str) -> np.ndarray:
    t = np.arange(480) / RATE
    if kind == "burst":
        return (0.6 * np.sin(2 * np.pi * 4000 * t)).astype(np.float32)
    if kind == "sustain":
        return (0.25 * np.sin(2 * np.pi * 4000 * t)).astype(np.float32)
    return (0.01 * np.sin(2 * np.pi * 300 * t)).astype(np.float32)


def _locked() -> Groove:
    groove = Groove()
    groove.active = True
    groove.locked = True
    groove.bpm = 120.0
    groove.tension = 1.2
    return groove


class SnareFeatureTest(unittest.TestCase):
    def test_burst_raises_snare_and_sustain_suppresses_it(self):
        dsp = AudioDsp()
        now = 0.0
        for _ in range(30):  # 预热慢基线
            dsp.feed(_frame("quiet"), now)
            now += 0.03
        burst = dsp.feed(_frame("burst"), now)
        self.assertGreater(burst.snare, 0.3)
        now += 0.03
        for _ in range(120):  # 持续高频噪声 → 基线跟上，判为非突刺
            sustained = dsp.feed(_frame("sustain"), now)
            now += 0.03
        self.assertLess(sustained.snare, 0.2)

    def test_silence_has_no_snare(self):
        dsp = AudioDsp()
        features = dsp.feed(np.zeros(480, dtype=np.float32), 0.0)
        self.assertEqual(features.snare, 0.0)


class SnareAccentTest(unittest.TestCase):
    def _pose(self, groove, t, snare):
        # 只测军鼓通路：去掉小节重拍位，避免 bar accent 抢触发
        style = replace(get("funk"), accent_bar_beats=())
        loud = groove.pose_at(t, Features(1, 0.2, 0.9, 1.2, False, snare), style)
        quiet = groove.pose_at(t, Features(2, 0.2, 0.9, 1.2, False, 0.0), style)
        return abs(loud[0] - quiet[0]), loud

    def test_snare_triggers_accent_then_cools_down(self):
        groove = _locked()
        with patch("motion.groove.config", replace(config, music_snare_accent_enabled=True,
                                                  music_snare_cooldown_sec=1.8)):
            accent, _ = self._pose(groove, 0.0, 0.9)
            self.assertGreater(accent, 0.0)      # 军鼓触发一次大动作
            cooldown, _ = self._pose(groove, 0.2, 0.9)
            self.assertAlmostEqual(cooldown, 0.0, places=6)  # 冷却期内压制
            again, pose = self._pose(groove, 2.1, 0.9)       # 冷却结束再触发
            self.assertGreater(again, 0.0)
        self.assertLessEqual(abs(pose[0]), math.radians(13) + 1e-9)
        self.assertLessEqual(abs(pose[2]), math.radians(9) + 1e-9)
        self.assertLessEqual(abs(pose[3]), math.radians(30) + 1e-9)

    def test_disabled_or_inactive_never_triggers(self):
        groove = _locked()
        with patch("motion.groove.config", replace(config, music_snare_accent_enabled=False)):
            accent, _ = self._pose(groove, 0.0, 1.0)
        self.assertAlmostEqual(accent, 0.0, places=6)
        idle = Groove()
        with patch("motion.groove.config", replace(config, music_snare_accent_enabled=True)):
            self.assertEqual(idle.pose_at(0.0, Features(1, 0.2, 0.0, 1.0, False, 1.0)),
                             (0.0, 0.0, 0.0, 0.0, 0.0))

    def test_ambient_ignores_snare(self):
        groove = _locked()
        with patch("motion.groove.config", replace(config, music_snare_accent_enabled=True)):
            accent, _ = self._pose(groove, 0.0, 1.0)
            ambient = groove.pose_at(0.0, Features(3, 0.2, 0.9, 1.2, False, 1.0), get("ambient"))
            base = groove.pose_at(0.0, Features(4, 0.2, 0.9, 1.2, False, 0.0), get("ambient"))
        self.assertGreater(accent, 0.0)
        self.assertEqual(ambient, base)


if __name__ == "__main__":
    unittest.main()
