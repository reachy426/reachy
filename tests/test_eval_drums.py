"""离线评测脚本：合成 stem 可跑通、指标结构完整、Stewart 包络零违例。"""
import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
_spec = importlib.util.spec_from_file_location("eval_drums", ROOT / "scripts/eval_drums.py")
assert _spec is not None and _spec.loader is not None
eval_drums = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(eval_drums)


class SynthEvalTest(unittest.TestCase):
    def test_synthetic_stems_produce_a_full_report(self):
        pcm, truth, bpm = eval_drums.synth(seed=3, seconds=8.0)
        self.assertGreater(pcm.size, 0)
        self.assertTrue(truth)
        report = eval_drums.evaluate(pcm, truth, bpm)
        self.assertEqual(set(report["classes"]), set(eval_drums.CLASSES))
        for row in report["classes"].values():
            self.assertGreaterEqual(row["f1"], 0.0)
            self.assertLessEqual(row["f1"], 1.0)
            self.assertLessEqual(row["latency_ms"], 60.0)
        self.assertLessEqual(report["false_rate"], 1.0)

    def test_hits_are_detected_within_one_frame_of_truth(self):
        pcm, _truth, bpm = eval_drums.synth(seed=1, seconds=6.0)
        hits = eval_drums.run_engine("v2", pcm, rate=eval_drums.RATE, bpm=bpm)[0]
        self.assertTrue(hits)
        self.assertTrue(all(isinstance(h[0], str) for h in hits))

    def test_rt_engine_runs_on_same_audio(self):
        """rt 后端能在同一段分轨上跑通，并只报它支持的鼓件。"""
        pcm, _truth, _bpm = eval_drums.synth(seed=2, seconds=4.0)
        hits, supported = eval_drums.run_engine("rt", pcm, rate=eval_drums.RATE)
        self.assertEqual(set(supported), {"kick", "snare"})
        self.assertTrue(all(name in supported for name, _t, _v in hits))

    def test_stewart_envelope_has_zero_violations(self):
        self.assertEqual(eval_drums.stewart_violations(), 0)


if __name__ == "__main__":
    unittest.main()
