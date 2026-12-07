"""8 大混音母类：关键词归并、干扰切除、母类模板下的鼓点分离。"""
import unittest

import numpy as np

from motion.audio_dsp import AudioDsp
from motion.drum_profiles import PROFILES, mother_class, profile_for

RATE, FRAME = 16000, 480
QUIET = np.zeros(FRAME * 10, dtype=np.float32)


def _frames(x):
    return [x[i * FRAME:(i + 1) * FRAME] for i in range(len(x) // FRAME)]


def _tone(parts, n=FRAME * 10):
    t = np.arange(n) / RATE
    out = np.zeros(n)
    for hz, amp, decay in parts:
        out += amp * np.sin(2 * np.pi * hz * t) * np.exp(-t * decay)
    return out.astype(np.float32)


def _band_noise(lo, hi, amp=0.30, decay=55, seed=3, n=FRAME * 10):
    rng = np.random.default_rng(seed)
    spec = np.fft.rfft(rng.standard_normal(n))
    freq = np.fft.rfftfreq(n, 1 / RATE)
    spec[(freq < lo) | (freq > hi)] = 0.0
    wave = np.fft.irfft(spec, n)
    wave /= max(1e-12, float(np.max(np.abs(wave))))
    return (amp * wave * np.exp(-np.arange(n) / RATE * decay)).astype(np.float32)


def _hits(wave, genre):
    """按母类模板跑一遍，返回 [(帧号, {通道: 强度})]。"""
    dsp = AudioDsp(engine="legacy")
    dsp.set_genre(genre)
    now, out = 0.0, []
    for i, frame in enumerate(_frames(np.concatenate([QUIET, wave]))):
        feat = dsp.feed(frame, now)
        now += 0.03
        fired = {k: getattr(feat, k) for k in ("kick", "tom", "snare", "hat")
                 if getattr(feat, k) > 0}
        if fired:
            out.append((i - 10, fired))
    return out


class PriorityTest(unittest.TestCase):
    def test_tie_break_follows_spec_specificity(self):
        from motion.drum_profiles import PRIORITY, mother_class

        self.assertEqual(PRIORITY[0], "metal")
        self.assertEqual(PRIORITY[-1], "pop")
        # 同票时按 metal > edm > hiphop > funk > rnb > rock > acoustic > pop
        self.assertEqual(mother_class(["rock", "funk"]), "funk")
        self.assertEqual(mother_class(["soul", "rock"]), "rnb")   # 同长度 4 → rnb 优先
        self.assertEqual(mother_class(["edm", "rap"]), "edm")     # 同长度 3 → edm 优先


class MotherClassTest(unittest.TestCase):
    def test_spotify_micro_genres_collapse_to_eight_classes(self):
        cases = (
            (["australian rock", "hard rock"], "rock"),
            (["dance pop", "edm"], "edm"),
            (["southern hip hop", "trap"], "hiphop"),
            (["death metal", "metalcore"], "metal"),
            (["neo soul", "r&b"], "rnb"),
            (["p-funk", "disco"], "funk"),
            (["singer-songwriter", "folk"], "acoustic"),
            (["k-pop"], "pop"),
        )
        for genres, expected in cases:
            with self.subTest(genres=genres):
                self.assertEqual(mother_class(genres), expected)
        self.assertEqual(mother_class([]), "pop")           # 全不中给默认

    def test_every_class_defines_six_drum_parts(self):
        for name in ("edm", "hiphop", "rock", "metal", "funk", "rnb", "pop", "acoustic"):
            with self.subTest(profile=name):
                prof = PROFILES[name]
                self.assertEqual(len(prof.bands), 6)
                self.assertEqual(set(prof.thr), set(prof.bands))
                self.assertEqual(set(prof.dead_ms), set(prof.bands))
                self.assertTrue(prof.cut, "必须有干扰切除频段")

    def test_preset_names_map_to_templates(self):
        self.assertEqual(profile_for("hiphop").name, "hiphop")
        self.assertEqual(profile_for("indie").name, "rock")
        self.assertEqual(profile_for("house").name, "edm")
        self.assertEqual(profile_for("unknown-genre").name, "pop")


class AntiMaskingTest(unittest.TestCase):
    def test_hiphop_cuts_808_tail_so_kick_stays_silent(self):
        rumble = _tone([(50, 0.5, 0.4)], n=FRAME * 30)      # 持续 808
        self.assertEqual(_hits(rumble, "hiphop"), [])

    def test_rock_cut_removes_guitar_wall_from_snare(self):
        guitar = _tone([(800, 0.35, 0.3), (1600, 0.3, 0.3), (2400, 0.25, 0.3)],
                       n=FRAME * 20)
        for _frame, fired in _hits(guitar, "rock"):
            self.assertNotIn("snare", fired)

    def test_edm_kick_clap_hihat_all_fire_together(self):
        mix = _tone([(90, 0.5, 25), (2500, 0.25, 90)])          # kick
        mix = mix + _tone([(200, 0.22, 25)])                    # clap 鼓腔
        mix = mix + _band_noise(2300, 4500, seed=5)              # clap 响弦
        mix = mix + _band_noise(4800, 7800, decay=110, seed=9)   # hihat
        fired = _hits(mix.astype(np.float32), "edm")[0][1]
        for name in ("kick", "snare", "hat"):
            self.assertIn(name, fired)
            self.assertGreater(fired[name], 0.3)

    def test_switching_template_changes_state(self):
        dsp = AudioDsp(engine="legacy")
        dsp.set_genre("hiphop")
        self.assertEqual(dsp.genre, "hiphop")
        dsp.set_genre("metal")
        self.assertEqual(dsp.genre, "metal")
        self.assertEqual(dsp._hat_peak.dead, 0.035)              # metal hihat 35ms
        self.assertEqual(dsp._kick_peak.dead, 0.055)             # metal kick 55ms


if __name__ == "__main__":
    unittest.main()
