"""音乐律动：节拍估计、人声让位、叠加不越界。"""
import contextlib
import io
import math
import unittest
from unittest.mock import Mock

from motion.affect import Affect
from motion.gaze import GazeController
from motion.groove import Groove
from motion.idle import IdleAnimation
from motion.mixer import MotionMixer
from motion.talking import BodyCue, GestureOverlay, HeadLimiter, TalkingAnimation


def _drive(groove, bpm=120.0, seconds=5.0, voice=False, allowed=True, step=0.02, start=0.0):
    period = 60.0 / bpm
    out = []
    t = start
    while t < start + seconds:
        on_beat = ((t - start) % period) < step
        groove.update(0.2 if on_beat else 0.01, t, voice=voice, allowed=allowed)
        out.append(groove.active)
        t += step
    return out


class GrooveTest(unittest.TestCase):
    def test_detects_stable_beat_then_follows_bpm(self):
        groove = Groove()
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            active = _drive(groove)
        self.assertTrue(any(active))
        self.assertTrue(groove.active)
        self.assertAlmostEqual(groove.bpm, 120.0, delta=8.0)
        self.assertIn("[GROOVE] 跟随节拍", buffer.getvalue())
        poses = [groove.pose_at(t) for t in (0.0, 0.1, 0.2, 0.3)]
        self.assertTrue(all(len(pose) == 4 for pose in poses))
        self.assertTrue(all(abs(pose[0]) <= math.radians(9.0) + 1e-9 for pose in poses))
        self.assertTrue(all(abs(pose[2]) <= math.radians(7.0) + 1e-9 for pose in poses))
        self.assertTrue(any(abs(pose[0]) > 0 for pose in poses))

    def test_voice_or_busy_state_yields_immediately(self):
        groove = Groove()
        with contextlib.redirect_stdout(io.StringIO()):
            _drive(groove)
        self.assertTrue(groove.active)
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            groove.update(0.3, 9.0, voice=True, allowed=True)
        self.assertFalse(groove.active)
        self.assertEqual(groove.pose_at(9.0), (0.0, 0.0, 0.0, 0.0))
        self.assertIn("让位（人声）", buffer.getvalue())
        with contextlib.redirect_stdout(io.StringIO()):
            _drive(groove, start=10.0, seconds=5.0)
        self.assertTrue(groove.active)
        with contextlib.redirect_stdout(io.StringIO()):
            groove.update(0.3, 30.0, voice=False, allowed=False)
        self.assertFalse(groove.active)

    def test_disabled_never_activates(self):
        groove = Groove(enabled=False)
        _drive(groove)
        self.assertFalse(groove.active)
        self.assertEqual(groove.pose_at(1.0), (0.0, 0.0, 0.0, 0.0))


def _spikes(groove, times, duration=5.0, step=0.02):
    t, idx, active = 0.0, 0, []
    while t < duration:
        hit = idx < len(times) and abs(t - times[idx]) < step / 2
        if hit:
            idx += 1
        groove.update(0.2 if hit else 0.01, t, voice=False, allowed=True)
        active.append(groove.active)
        t += step
    return active


class GrooveTuningTest(unittest.TestCase):
    def test_bpm_bounds_are_65_to_160(self):
        for bpm in (65.0, 120.0, 160.0):
            groove = Groove()
            with contextlib.redirect_stdout(io.StringIO()):
                _drive(groove, bpm=bpm, seconds=8.0)
            self.assertTrue(groove.active, f"{bpm} BPM 应被接受")
            self.assertAlmostEqual(groove.bpm, bpm, delta=8.0)
        for bpm in (60.0, 170.0, 175.0, 200.0):
            groove = Groove()
            with contextlib.redirect_stdout(io.StringIO()):
                _drive(groove, bpm=bpm, seconds=8.0)
            self.assertFalse(groove.active, f"{bpm} BPM 应被拒绝")

    def test_irregular_speech_onsets_are_rejected(self):
        groove = Groove()
        # 说话顿挫：间隔忽长忽短，变异系数远超阈值
        times = [0.30, 0.85, 1.10, 1.75, 2.00, 2.70, 3.00, 3.80, 4.10, 5.00]
        with contextlib.redirect_stdout(io.StringIO()):
            _spikes(groove, times)
        self.assertFalse(groove.active)
        self.assertEqual(groove.pose_at(1.0), (0.0, 0.0, 0.0, 0.0))


class LowBandRealMusicTest(unittest.TestCase):
    def test_low_band_music_with_jitter_locks_65_to_160(self):
        import random

        rng = random.Random(11)
        groove = Groove()
        period, t, next_beat = 0.5, 0.0, 0.0   # 120 BPM
        with contextlib.redirect_stdout(io.StringIO()):
            while t < 9.0:
                jitter = next_beat + rng.uniform(-0.03, 0.03)  # 真实外放的小幅抖动
                hit = t >= jitter
                if hit:
                    next_beat += period
                groove.update(0.25 if hit else 0.02, t, voice=False, allowed=True,
                              low_rms=0.22 if hit else 0.05)
                t += 0.02
        self.assertTrue(groove.active)
        self.assertTrue(65.0 <= groove.bpm <= 160.0, groove.bpm)

    def test_talking_still_blocks_groove(self):
        groove = Groove()
        with contextlib.redirect_stdout(io.StringIO()):
            _drive(groove, voice=True)
        self.assertFalse(groove.active)

    def test_fallback_pose_keeps_music_alive_without_bpm(self):
        groove = Groove(enabled=False)
        self.assertEqual(groove.fallback_pose(1.0, 0.05), (0.0, 0.0, 0.0, 0.0))  # 未开听歌模式
        groove.enabled = True
        pitch, yaw, roll, _antenna = groove.fallback_pose(1.0, 0.05)
        self.assertLessEqual(abs(pitch), math.radians(9.0) + 1e-9)
        self.assertLessEqual(abs(yaw), math.radians(4.0) + 1e-9)
        self.assertLessEqual(abs(roll), math.radians(7.0) + 1e-9)
        self.assertNotEqual((pitch, yaw, roll), (0.0, 0.0, 0.0))


class GrooveMixTest(unittest.TestCase):
    def test_music_layer_stays_inside_hard_caps(self):
        mixer = MotionMixer(IdleAnimation(Mock()), TalkingAnimation(), GazeController(6, 4),
                            GestureOverlay(), BodyCue(), HeadLimiter(), Affect(), seed=3)
        last = (0.0, 0.0)
        worst = math.radians(999)
        for step in range(80):
            dt = 0.02
            head, _antennas, _body = mixer.compose(
                step * dt, dt, step * dt, speaking=False, rms=0.0, face=(1.0, 1.0),
                gaze_gain=1.0, groove=(math.radians(9), math.radians(6),
                                       math.radians(7), math.radians(30)))
            yaw = math.degrees(math.atan2(head[1, 0], head[0, 0]))
            pitch = math.degrees(math.atan2(-head[2, 0], math.hypot(head[0, 0], head[1, 0])))
            self.assertLessEqual(abs(yaw), 6.0 + 1e-6)
            self.assertLessEqual(abs(pitch), 9.0 + 1e-6)  # 音乐态放宽到 9°
            worst = min(worst, 28.0 * dt - math.dist(last, (yaw, pitch)))
            last = (yaw, pitch)
        self.assertGreaterEqual(worst, -1e-6)
        self.assertGreater(last[1], 4.0)  # 确实超出非音乐态 4° 上限


if __name__ == "__main__":
    unittest.main()
