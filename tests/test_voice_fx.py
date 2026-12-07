"""RobotVoiceFX：跨块状态连续、无爆音、预设/热更新行为。"""
from __future__ import annotations

import json
import time
import unittest

import numpy as np

from voice_fx import FX_PRESETS, RobotVoiceFX

RATE = 16000


def _tone(seconds: float = 0.6, freq: float = 220.0) -> np.ndarray:
    t = np.arange(int(RATE * seconds)) / RATE
    return (0.35 * np.sin(2 * np.pi * freq * t)).astype(np.float32)


class PresetTableTest(unittest.TestCase):
    def test_all_presets_share_the_same_parameter_set(self):
        keys = set(FX_PRESETS["clean"])
        for name, preset in FX_PRESETS.items():
            self.assertEqual(set(preset), keys, name)
        self.assertEqual(len(FX_PRESETS), 5)

    def test_bandpass_windows_are_ordered_and_sane(self):
        for name, preset in FX_PRESETS.items():
            self.assertLess(preset["bp_low"], preset["bp_high"], name)
            self.assertGreaterEqual(preset["crush_step"], 1, name)


class StreamingStateTest(unittest.TestCase):
    def test_chunked_output_matches_single_pass(self):
        """分块与整段必须逐样本一致 → 相位/延迟/滤波器状态真的跨块保留。"""
        signal = _tone()
        for name in ("eve_cute", "walle_metal", "pocket_bot", "tiny_spk"):
            whole = RobotVoiceFX(name, params_path=None).process(signal)
            fx = RobotVoiceFX(name, params_path=None)
            pieces = [fx.process(signal[i:i + 1600]) for i in range(0, signal.size, 1600)]
            self.assertLess(float(np.max(np.abs(whole - np.concatenate(pieces)))), 1e-5, name)

    def test_chunk_boundaries_do_not_click(self):
        signal = _tone(1.0, 180.0)
        fx = RobotVoiceFX("walle_metal", params_path=None)
        pieces = [fx.process(signal[i:i + 1600]) for i in range(0, signal.size, 1600)]
        out = np.concatenate(pieces)
        step = np.abs(np.diff(out))
        seams = [abs(out[i * 1600] - out[i * 1600 - 1]) for i in range(1, len(pieces))]
        self.assertLess(max(seams), 4.0 * float(np.median(step)))

    def test_clean_preset_is_transparent(self):
        signal = _tone(0.2)
        out = RobotVoiceFX("clean", params_path=None).process(signal)
        self.assertTrue(np.allclose(out, signal, atol=1e-4))

    def test_output_stays_in_range_and_keeps_signal(self):
        signal = _tone(0.5)
        for name in FX_PRESETS:
            out = RobotVoiceFX(name, params_path=None).process(signal * 3.0)
            self.assertLessEqual(float(np.max(np.abs(out))), 1.0 + 1e-6, name)
            self.assertGreater(float(np.sqrt(np.mean(out ** 2))), 0.0, name)

    def test_empty_chunk_is_harmless(self):
        fx = RobotVoiceFX("eve_cute", params_path=None)
        self.assertEqual(fx.process(np.zeros(0, dtype=np.float32)).size, 0)


class HotReloadTest(unittest.TestCase):
    def test_params_file_is_exported_then_hot_reloaded(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fx_params.json"
            fx = RobotVoiceFX("eve_cute", params_path=path)
            self.assertTrue(path.exists())
            self.assertEqual(json.loads(path.read_text())["ring_freq"],
                             FX_PRESETS["eve_cute"]["ring_freq"])
            merged = dict(FX_PRESETS["eve_cute"], ring_depth=0.5, mix=0.4)
            path.write_text(json.dumps(merged, indent=2))
            deadline = time.monotonic() + 1.5
            while time.monotonic() < deadline and fx.params()["ring_depth"] < 0.5:
                time.sleep(0.05)
            fx.close()
            self.assertAlmostEqual(fx.params()["ring_depth"], 0.5)
            self.assertAlmostEqual(fx.params()["mix"], 0.4)

    def test_broken_json_is_ignored(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fx_params.json"
            fx = RobotVoiceFX("tiny_spk", params_path=path)
            before = fx.params()
            path.write_text("{not json")
            time.sleep(0.8)
            fx.close()
            self.assertEqual(fx.params(), before)

    def test_set_preset_switches_and_unknown_is_rejected(self):
        fx = RobotVoiceFX("clean", params_path=None)
        self.assertTrue(fx.set_preset("walle_metal"))
        self.assertEqual(fx.params()["ring_freq"], FX_PRESETS["walle_metal"]["ring_freq"])
        self.assertFalse(fx.set_preset("nope"))
        self.assertEqual(fx.preset, "walle_metal")


if __name__ == "__main__":
    unittest.main()
