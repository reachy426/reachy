"""WallePetEngine / ProceduralSynth：拟声合成都可控、姿态平滑且有上限。"""
from __future__ import annotations

import math
import unittest

import numpy as np

from walle_pet import ACTIONS, IDLE_YAWN_SEC, ProceduralSynth, WallePetEngine

RATE = 16000


class ProceduralSynthTest(unittest.TestCase):
    def setUp(self) -> None:
        self.synth = ProceduralSynth(RATE)

    def test_chirp_length_and_slope(self):
        clip = self.synth.chirp(400.0, 1200.0, 0.3)
        self.assertAlmostEqual(clip.size / RATE, 0.3, delta=0.01)
        head = np.fft.rfft(clip[: clip.size // 2] * np.hanning(clip.size // 2))
        tail = np.fft.rfft(clip[clip.size // 2:] * np.hanning(clip.size // 2))
        f_head = np.argmax(np.abs(head)) * RATE / (clip.size // 2)
        f_tail = np.argmax(np.abs(tail)) * RATE / (clip.size // 2)
        self.assertGreater(f_tail, f_head * 1.5)   # 升调滑音真的在升

    def test_chirp_fades_avoid_clicks(self):
        clip = self.synth.chirp(500.0, 900.0, 0.2)
        self.assertLess(abs(float(clip[0])), 1e-3)
        self.assertLess(abs(float(clip[-1])), 1e-3)

    def test_servo_whir_is_short_and_quiet(self):
        clip = self.synth.servo_whir()
        self.assertAlmostEqual(clip.size / RATE, 0.06, delta=0.01)
        self.assertLess(float(np.max(np.abs(clip))), 0.3)

    def test_whistle_concatenates_notes(self):
        clip = self.synth.whistle([(800.0, 1000.0, 0.1), (1200.0, 1400.0, 0.1)], gap=0.0)
        self.assertAlmostEqual(clip.size / RATE, 0.2, delta=0.02)


class EngineTest(unittest.TestCase):
    def test_every_action_plays_audio_and_holds_pose(self):
        for k, name in enumerate(ACTIONS):
            engine = WallePetEngine()
            now = 1000.0 + 10.0 * k
            self.assertTrue(engine.trigger(name, now), name)
            audio = np.concatenate(engine.drain())
            self.assertGreater(audio.size, 0, name)
            self.assertTrue(engine.busy(now + 0.01), name)
            self.assertFalse(engine.busy(now + 5.0), name)

    def test_busy_engine_rejects_second_trigger(self):
        engine = WallePetEngine()
        self.assertTrue(engine.trigger("curious", 500.0))
        self.assertFalse(engine.trigger("surprised", 500.1))

    def test_unknown_action_is_rejected(self):
        self.assertFalse(WallePetEngine().trigger("dance", 1.0))

    def test_tick_is_smooth_and_bounded(self):
        engine = WallePetEngine()
        engine.trigger("love_cat", 200.0)
        poses = [engine.tick_50hz(200.0 + i * 0.02, 0.02) for i in range(150)]
        steps = [max(abs(a - b) for a, b in zip(poses[i], poses[i + 1], strict=True))
                 for i in range(len(poses) - 1)]
        self.assertLess(max(steps), math.radians(4.5))          # 一阶低通 + 速度钳位
        self.assertLess(max(abs(v) for pose in poses for v in pose), math.radians(40.0))

    def test_idle_keeps_breathing_micro_motion(self):
        engine = WallePetEngine()
        poses = [engine.tick_50hz(300.0 + i * 0.02, 0.02) for i in range(500)]
        spread = max(p[1] for p in poses) - min(p[1] for p in poses)
        self.assertGreater(spread, math.radians(0.5))            # 不是死平线
        self.assertLess(spread, math.radians(6.0))               # 也不夸张

    def test_yawn_after_idle_then_sleep_and_wake(self):
        engine = WallePetEngine(now=0.0)
        self.assertFalse(engine.maybe_yawn(IDLE_YAWN_SEC - 1.0))
        self.assertTrue(engine.maybe_yawn(IDLE_YAWN_SEC + 1.0))
        self.assertTrue(engine.sleeping)
        self.assertFalse(engine.maybe_yawn(IDLE_YAWN_SEC + 5.0))  # 不重复
        engine.note(IDLE_YAWN_SEC + 6.0)
        engine.tick_50hz(IDLE_YAWN_SEC + 10.0, 0.02)
        self.assertFalse(engine.sleeping)

    def test_drain_empties_queue(self):
        engine = WallePetEngine()
        engine.trigger("greet", 10.0)
        self.assertEqual(len(engine.drain()), 1)
        self.assertEqual(engine.drain(), [])


if __name__ == "__main__":
    unittest.main()
