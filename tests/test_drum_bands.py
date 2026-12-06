"""四频段鼓组：纯瞬时点火、共现抑制、Stewart 联合限幅、天线与 BPM 开关。"""
import math
import unittest
from dataclasses import replace
from unittest import mock

import numpy as np

from config import config
from motion.audio_dsp import AudioDsp, Features
from motion.groove import Groove
from motion.hit_hold import HitHold
from music.presets import get

RATE = 16000
FRAME = 480
QUIET = np.zeros(FRAME, dtype=np.float32)


def _frames(x: np.ndarray) -> list[np.ndarray]:
    return [x[i * FRAME:(i + 1) * FRAME] for i in range(len(x) // FRAME)]


def _tone_hit(parts, n=FRAME * 8) -> np.ndarray:
    t = np.arange(n) / RATE
    out = np.zeros(n)
    for hz, amp, decay in parts:
        out += amp * np.sin(2 * np.pi * hz * t) * np.exp(-t * decay)
    return out.astype(np.float32)


def _band_noise(lo, hi, amp=0.30, decay=55, n=FRAME * 10, seed=3) -> np.ndarray:
    rng = np.random.default_rng(seed)
    raw = rng.standard_normal(n)
    spec = np.fft.rfft(raw)
    freq = np.fft.rfftfreq(n, 1 / RATE)
    spec[(freq < lo) | (freq > hi)] = 0.0
    wave = np.fft.irfft(spec, n)
    wave /= max(1e-12, float(np.max(np.abs(wave))))
    return (amp * wave * np.exp(-np.arange(n) / RATE * decay)).astype(np.float32)


def _run(wave, preroll=10):
    """静音预热后注入波形，返回 [(帧号, 四通道值)] 的点火帧。"""
    dsp = AudioDsp()
    now, hits = 0.0, []
    for i, frame in enumerate(_frames(np.concatenate([np.zeros(FRAME * preroll, np.float32), wave]))):
        feat = dsp.feed(frame, now)
        now += 0.03
        vals = {k: getattr(feat, k) for k in ("kick", "tom", "snare", "hat") if getattr(feat, k) > 0}
        if vals:
            hits.append((i - preroll, vals))
    return hits


KICK = _tone_hit([(90, 0.5, 25), (2500, 0.25, 90)])
TOM = _tone_hit([(220, 0.5, 22), (1300, 0.12, 180)])
SNARE = (_band_noise(2200, 4800) + _tone_hit([(200, 0.22, 25)], n=FRAME * 10)).astype(np.float32)
HIHAT = _band_noise(4800, 7800, decay=110, seed=9)
BASS = _tone_hit([(80, 0.5, 0.4)], n=FRAME * 30)
VOICE = _tone_hit([(220, 0.3, 0.3), (440, 0.25, 0.3), (880, 0.2, 0.3),
                   (1320, 0.2, 0.3), (3000, 0.15, 0.3)], n=FRAME * 30)


class IgniteTest(unittest.TestCase):
    def test_each_drum_fires_once_on_its_own_band(self):
        for name, wave, key in (("kick", KICK, "kick"), ("tom", TOM, "tom"),
                                ("snare", SNARE, "snare"), ("hihat", HIHAT, "hat")):
            with self.subTest(drum=name):
                hits = _run(wave)
                self.assertEqual(len(hits), 1)          # 只在起音峰值帧点火
                self.assertGreater(hits[0][1][key], 0.3)

    def test_no_trailing_retrigger(self):
        hits = _run(np.concatenate([KICK, np.zeros(FRAME * 10, np.float32)]))
        self.assertEqual([h[0] for h in hits], [1])

    def test_sustained_bass_and_vocal_do_not_hit(self):
        for name, wave in (("bass", BASS), ("voice", VOICE)):
            with self.subTest(src=name):
                for _frame, vals in _run(wave):
                    self.assertNotIn("kick", vals, name)
                    self.assertNotIn("snare", vals, name)


class IndependentChannelTest(unittest.TestCase):
    def test_same_frame_kick_snare_hihat_all_fire(self):
        mix = _tone_hit([(90, 0.5, 25), (2500, 0.25, 90)], n=FRAME * 10)
        mix = mix + _tone_hit([(200, 0.22, 25)], n=FRAME * 10)   # 鼓腔
        mix = mix + _band_noise(2200, 4500, seed=5)              # 响弦
        mix = (mix + _band_noise(4800, 7800, decay=110, seed=9)).astype(np.float32)
        vals = [h[1] for h in _run(mix)]
        self.assertTrue(vals, "同拍应至少有一条脉冲")
        fired = vals[0]
        for name in ("kick", "snare", "hat"):
            self.assertIn(name, fired, f"{name} 被抹零")
            self.assertGreater(fired[name], 0.3, name)

    def test_edm_tom_and_hihat_reach_pulse(self):
        mix = (_tone_hit([(90, 0.5, 25), (2500, 0.25, 90)], n=FRAME * 10)
               + _tone_hit([(180, 0.45, 22), (1400, 0.12, 180)], n=FRAME * 10)
               + _band_noise(4800, 7800, decay=110, seed=9)).astype(np.float32)
        fired = _run(mix)[0][1]
        self.assertIn("tom", fired)
        self.assertIn("hat", fired)
        self.assertGreater(fired["tom"], 0.3)
        self.assertGreater(fired["hat"], 0.3)

    def test_weak_hihat_still_fires_next_to_kick(self):
        mix = (_tone_hit([(90, 0.5, 25), (2500, 0.25, 90)], n=FRAME * 10)
               + _band_noise(4800, 7800, amp=0.05, decay=90, seed=11)).astype(np.float32)
        fired = _run(mix)[0][1]
        self.assertIn("hat", fired)                    # 4.8–7.8k 能量弱也能归一化到满幅
        self.assertGreater(fired["hat"], 0.3)

    def test_guitar_strum_never_reads_as_snare(self):
        strum = _tone_hit([(196, 0.25, 30), (392, 0.3, 30), (784, 0.28, 30),
                           (1568, 0.25, 30), (2600, 0.18, 40), (3136, 0.2, 30)],
                          n=FRAME * 10)
        for _frame, vals in _run(strum):
            self.assertNotIn("snare", vals)            # 缺 160–260 鼓腔支撑


def _feat(*, seq=1, snare=0.0, kick=0.0, hat=0.0, tom=0.0):
    return Features(seq, 0.2, 0.0, 1.2, False, snare, kick, hat, tom)


def _groove() -> Groove:
    groove = Groove()
    groove.active = True
    groove.locked = True
    groove.bpm = 120.0
    groove.tension = 1.2
    return groove


class MapTest(unittest.TestCase):
    def test_snare_cooldown_blocks_repeat(self):
        groove, style = _groove(), get("funk")
        first = groove.pose_at(0.0, _feat(snare=1.0), style)
        blocked = groove.pose_at(1.0, _feat(seq=2, snare=1.0), style)
        again = groove.pose_at(1.8, _feat(seq=3, snare=1.0), style)
        self.assertGreater(abs(first[1]), math.radians(2))
        self.assertAlmostEqual(blocked[1] - groove.pose_at(1.0, _feat(seq=4), style)[1], 0.0, 5)
        self.assertGreater(abs(again[1]), math.radians(2))

    def test_hihat_moves_only_antennas(self):
        groove, style = _groove(), get("funk")
        quiet = groove.pose_at(0.5, _feat(seq=1), style)
        hat = groove.pose_at(0.5, _feat(seq=2, hat=1.0), style)
        for axis in range(3):                            # 头部三轴不受踩镲影响
            self.assertAlmostEqual(hat[axis], quiet[axis], places=6)
        self.assertGreater(hat[3] - quiet[3], math.radians(1))
        self.assertLess(hat[4] - quiet[4], -math.radians(1))   # 反相

    def test_tom_rolls_head(self):
        groove, style = _groove(), get("funk")
        base = groove.pose_at(0.3, _feat(seq=1), style)
        tom = groove.pose_at(0.3, _feat(seq=2, tom=1.0), style)
        self.assertGreater(abs(tom[2] - base[2]), math.radians(2))

    def test_extreme_stack_stays_inside_stewart_envelope(self):
        groove, style = _groove(), get("funk")
        pose = groove.pose_at(0.0, _feat(seq=1, kick=1.0, snare=1.0, tom=1.0), style)
        self.assertLessEqual(abs(pose[0]) + abs(pose[2]), math.radians(24) + 1e-9)
        self.assertLessEqual(abs(pose[0]), math.radians(16) + 1e-9)
        hold = HitHold()
        hold.note(_feat(seq=1, kick=1.0, snare=1.0, tom=1.0), 0.0)
        mixed = hold.add((math.radians(20), 0.0, math.radians(25), 0.0, 0.0), 0.05)
        self.assertLessEqual(abs(mixed[0]) + abs(mixed[2]), math.radians(24) + 1e-9)

    def test_hit_hold_snare_respects_cooldown(self):
        hold = HitHold()
        hold.note(_feat(seq=1, snare=1.0), 0.0)      # 点火帧
        hold.note(_feat(seq=2), 0.1)                 # 回落
        hold.note(_feat(seq=3, snare=1.0), 1.0)      # 冷却期内：丢弃
        self.assertAlmostEqual(hold._snare_at, 0.0)
        hold.note(_feat(seq=4), 1.1)
        hold.note(_feat(seq=5, snare=1.0), 1.8)      # 冷却结束：放行
        self.assertAlmostEqual(hold._snare_at, 1.8)


class BpmSwitchTest(unittest.TestCase):
    def test_bpm_motion_switch_keeps_status_line(self):
        groove, style = _groove(), get("indie")
        loud = _feat(seq=1) 
        with mock.patch("motion.groove.config", replace(config, music_bpm_motion=False)):
            still = groove.pose_at(0.4, loud, style)
        with mock.patch("motion.groove.config", replace(config, music_bpm_motion=True)):
            moving = groove.pose_at(0.4, loud, style)
        self.assertGreater(abs(moving[0]), abs(still[0]))
        self.assertIn("BPM", groove.status_line(loud))   # 日志照旧输出预估 BPM


if __name__ == "__main__":
    unittest.main()
