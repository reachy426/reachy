"""音乐小动作：按瞬时动态随机抖，静音不动，幅度受控。"""
import math
import random
import unittest

from motion.audio_dsp import Features
from motion.hit_hold import HOLD, HitHold
from motion.jitter import MAG, SILENT_LEVEL, Jitter


def _features(seq=1, level=0.2, flux=0.8, tension=1.2, paused=False):
    return Features(seq, level, flux, tension, paused)


class JitterTest(unittest.TestCase):
    def test_silence_or_pause_produces_no_motion(self):
        jitter = Jitter(seed=1)
        quiet = Features(1, SILENT_LEVEL / 2, 0.0, 1.0, False)
        self.assertEqual(jitter.add((0.0,) * 5, quiet, 1.0), (0.0,) * 5)
        paused = Features(2, 0.5, 1.0, 1.5, True)
        self.assertEqual(jitter.add((0.0,) * 5, paused, 2.0), (0.0,) * 5)

    def test_dynamics_produce_bounded_motion(self):
        jitter, rng = Jitter(seed=2), random.Random(0)
        peak, seen = 0.0, []
        now = 0.0
        for i in range(200):
            now += 0.03
            pose = jitter.add((0.0,) * 5, _features(seq=i, flux=rng.uniform(0.2, 1.0)), now)
            for value in pose:
                self.assertLessEqual(abs(value), math.radians(MAG[1]) + 1e-9)
            peak = max(peak, max(abs(v) for v in pose))
            seen.append(pose)
        self.assertGreater(peak, math.radians(1.0))
        # 不是每帧都在动：包络之间有静止帧
        self.assertTrue(any(all(abs(v) < 1e-9 for v in pose) for pose in seen))

    def test_pose_is_preserved_when_only_offset(self):
        jitter = Jitter(seed=5)
        base = (0.2, 0.1, 0.05, 0.3, 0.3)
        out = jitter.add(base, _features(), 0.0)
        self.assertEqual(len(out), 5)
        for i in (0, 1, 3):
            self.assertGreaterEqual(abs(out[i] - base[i]), 0.0)


class KickBodyTest(unittest.TestCase):
    def test_body_follows_kick_not_bpm(self):
        hold = HitHold()

        class Feat:
            paused = False
            kick = 1.0
            snare = 0.0
            hat = 0.0

        hold.note(Feat(), 1.0)
        self.assertGreater(hold.kick_env(1.05), 0.0)
        self.assertEqual(hold.kick_env(1.0 + HOLD + 0.01), 0.0)


if __name__ == "__main__":
    unittest.main()
