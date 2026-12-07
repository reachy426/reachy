"""律动引擎：三频段 flux + AGC + 自相关 BPM、瞬态、去重与限幅。"""
import contextlib
import io
import math
import random
import unittest
from unittest.mock import Mock

import numpy as np

from motion.affect import Affect
from motion.audio_dsp import AudioDsp, Features
from motion.gaze import GazeController
from motion.groove import Groove, _at
from motion.idle import IdleAnimation
from motion.mixer import MotionMixer, library_limits
from motion.talking import BodyCue, GestureOverlay, HeadLimiter, TalkingAnimation

RATE = 16000
FRAME = 480


def _frame(kick: bool, level: float = 0.02) -> np.ndarray:
    t = np.arange(FRAME) / RATE
    signal = level * np.sin(2 * np.pi * 400 * t)
    if kick:
        signal = signal + 0.6 * np.sin(2 * np.pi * 80 * t)
    return signal.astype(np.float32)


def _track(bpm: float, seconds: float = 12.0, *, jitter: float = 0.0, seed: int = 7):
    """合成 80Hz 底鼓点击轨：返回 (groove, dsp)。"""
    rng = random.Random(seed)
    dsp, groove = AudioDsp(engine="legacy"), Groove()
    period, t, next_beat = 60.0 / bpm, 0.0, 0.0
    with contextlib.redirect_stdout(io.StringIO()):
        while t < seconds:
            hit = t >= next_beat
            if hit:
                next_beat += period + rng.uniform(-jitter, jitter)
            groove.update(dsp.feed(_frame(hit), t), t, voice=False, allowed=True)
            t += 0.03
    return groove, dsp


class TempoTest(unittest.TestCase):
    def test_locks_120_bpm_with_confidence(self):
        groove, dsp = _track(120.0)
        self.assertTrue(groove.locked)
        self.assertAlmostEqual(groove.bpm, 120.0, delta=8.0)
        self.assertGreaterEqual(groove.confidence, 0.4)
        self.assertTrue(groove.active)
        self.assertGreater(dsp.snapshot().low_flux, 0.0)

    def test_boundaries_and_out_of_range_rejected(self):
        for bpm in (65.0, 160.0):
            groove, _ = _track(bpm, seconds=14.0)
            self.assertTrue(groove.locked, f"{bpm} 应被接受")
            self.assertGreaterEqual(groove.bpm, 65.0)
            self.assertLessEqual(groove.bpm, 160.0)
        for bpm in (58.0, 175.0, 200.0):
            groove, _ = _track(bpm, seconds=14.0)
            self.assertFalse(groove.locked, f"{bpm} 应被拒绝")

    def test_irregular_speech_onsets_never_lock(self):
        rng = random.Random(3)
        dsp, groove = AudioDsp(engine="legacy"), Groove()
        t, next_hit = 0.0, 0.0
        with contextlib.redirect_stdout(io.StringIO()):
            while t < 12.0:
                hit = t >= next_hit
                if hit:
                    next_hit += rng.uniform(0.12, 0.9)
                groove.update(dsp.feed(_frame(hit, 0.05), t), t, voice=False, allowed=True)
                t += 0.03
        self.assertFalse(groove.locked)
        self.assertLess(groove.confidence, 0.4)

    def test_duplicate_frames_do_not_drift_bpm(self):
        groove, dsp = _track(120.0)
        locked_bpm = groove.bpm
        sample = dsp.snapshot()
        for _ in range(200):  # 同一帧被 50Hz 循环重复喂 200 次
            groove.update(sample, 12.0, voice=False, allowed=True)
        self.assertAlmostEqual(groove.bpm, locked_bpm, delta=0.01)
        self.assertTrue(groove.locked)

    def test_voice_or_pause_fades_out(self):
        groove, dsp = _track(120.0)
        sample = dsp.feed(_frame(True), 12.01)
        with contextlib.redirect_stdout(io.StringIO()):
            groove.update(sample, 12.01, voice=True, allowed=True)
        self.assertFalse(groove.active)
        seq = sample.seq
        paused = Features(seq + 1, 0.0, 0.0, 1.0, True)
        with contextlib.redirect_stdout(io.StringIO()):
            groove.update(paused, 14.0, voice=False, allowed=True)
        self.assertFalse(groove.active)


class AutocorrBoundsTest(unittest.TestCase):
    def test_safe_index_clamps_any_position(self):
        self.assertEqual(_at(np.array([1.0, 2.0, 3.0]), 304), 3.0)
        self.assertEqual(_at(np.array([1.0, 2.0, 3.0]), -5), 1.0)
        self.assertEqual(_at(np.array([]), 7), 0.0)

    def test_267_frames_at_low_and_high_bpm_never_raises(self):
        for bpm in (60.0, 65.0, 70.0, 75.0, 120.0, 160.0):
            with self.subTest(bpm=bpm):
                dsp, groove = AudioDsp(engine="legacy"), Groove()
                period, t, nxt, frames = 60.0 / bpm, 0.0, 0.0, 0
                with contextlib.redirect_stdout(io.StringIO()):
                    while frames < 267:
                        hit = t >= nxt
                        if hit:
                            nxt += period
                        groove.update(dsp.feed(_frame(hit), t), t, voice=False, allowed=True)
                        t += 0.03
                        frames += 1
                self.assertGreaterEqual(groove.confidence, 0.0)
                if bpm < 65.0:
                    self.assertFalse(groove.locked)


class TransientTest(unittest.TestCase):
    def test_low_frequency_burst_drives_pitch_and_antenna(self):
        groove = Groove()
        groove.active = True
        quiet = groove.pose_at(0.0, Features(1, 0.03, 0.0, 1.0, False))
        burst = groove.pose_at(0.0, Features(2, 0.20, 0.6, 1.4, False))
        self.assertLessEqual(abs(quiet[0]), math.radians(13.0) + 1e-9)
        self.assertGreater(abs(burst[0]), abs(quiet[0]))
        self.assertLessEqual(abs(burst[0]), math.radians(13.0) + 1e-9)
        self.assertGreater(abs(burst[3]), abs(quiet[3]))
        self.assertEqual(len(burst), 5)  # 左右天线分开

    def test_status_lines(self):
        groove = Groove()
        self.assertEqual(groove.status_line(Features(1, 0.1, 0.2, 0.8, False)),
                         "[GROOVE] 瞬态/保底 (conf=0.00, agc=0.80)")
        groove.locked, groove.bpm, groove.confidence, groove.tension = True, 118.0, 0.62, 1.25
        self.assertEqual(groove.status_line(Features(2, 0.1, 0.2, 1.25, False)),
                         "[GROOVE] 锁拍 ~118 BPM (conf=0.62, agc=1.25)")


class GrooveMixTest(unittest.TestCase):
    def test_music_layer_stays_inside_relaxed_caps(self):
        mixer = MotionMixer(IdleAnimation(Mock()), TalkingAnimation(), GazeController(6, 4),
                            GestureOverlay(), BodyCue(), HeadLimiter(), Affect(), seed=3)
        limits = library_limits()
        rate = math.degrees(limits["rate"])
        yaw_cap = math.degrees(limits["yaw_cap"])
        last = (0.0, 0.0)
        for step in range(80):
            dt = 0.02
            head, _a, _b = mixer.compose(
                step * dt, dt, step * dt, speaking=False, rms=0.0, face=(1.0, 1.0),
                gaze_gain=1.0, groove=(math.radians(9), math.radians(6),
                                       math.radians(7), math.radians(30)))
            yaw = math.degrees(math.atan2(head[1, 0], head[0, 0]))
            pitch = math.degrees(math.atan2(-head[2, 0], math.hypot(head[0, 0], head[1, 0])))
            self.assertLessEqual(abs(yaw), yaw_cap + 1e-6)
            self.assertLessEqual(abs(pitch), 20.0 + 1e-6)
            self.assertLessEqual(math.dist(last, (yaw, pitch)), rate * dt + 1e-6)
            last = (yaw, pitch)
        self.assertGreater(last[1], 4.0)


if __name__ == "__main__":
    unittest.main()
