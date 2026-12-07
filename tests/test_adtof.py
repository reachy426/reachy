"""ADTOF 流式后端：特征对齐、因果峰选、AGC 电平不变性、四类事件接入。

模型/onnxruntime 缺失时相关用例自动跳过（CI 上不应因为没权重而红）。
"""
import unittest
from pathlib import Path

import numpy as np

from motion.adtof.features import HOP, N_BINS, SR, FeatureExtractor, build_filterbank
from motion.adtof.peaks import Picker, pick_peaks
from motion.drum_events import Features
from motion.onset_engine import OnsetEngine
from motion.rt_dsp.events import OnsetEvent

ONNX = Path.home() / "Desktop" / "adtof_framenn_w206.onnx"


def _have_runtime() -> bool:
    try:
        import onnxruntime  # noqa: F401

        from motion.adtof.stream import onnx_path

        onnx_path()
        return True
    except Exception:  # noqa: BLE001 — 无权重/无运行时都跳过
        return False


class FeatureTest(unittest.TestCase):
    def test_filterbank_rows_normalised(self) -> None:
        bank = build_filterbank()
        self.assertEqual(bank.shape, (N_BINS, 1024))
        self.assertTrue(np.allclose(bank.sum(axis=1), 1.0, atol=1e-5))

    def test_frame_alignment(self) -> None:
        """脉冲落在第 k 帧中心 → 该帧能量最大（center=True 对齐）。"""
        audio = np.zeros(SR, dtype=np.float32)
        centre = 50 * HOP
        audio[centre - 40:centre + 40] = 0.9
        rows = FeatureExtractor().push(audio)
        self.assertEqual(rows.shape[1], N_BINS)
        self.assertEqual(int(np.argmax(rows.mean(axis=1))), 50)

    def test_chunked_push_matches_single(self) -> None:
        rng = np.random.default_rng(0)
        audio = (rng.standard_normal(SR) * 0.1).astype(np.float32)
        single = FeatureExtractor().push(audio)
        fe = FeatureExtractor()
        parts = [fe.push(audio[i:i + 997]) for i in range(0, audio.size, 997)]
        chunked = np.concatenate([p for p in parts if p.size], axis=0)
        n = min(single.shape[0], chunked.shape[0])
        self.assertLess(float(np.abs(single[:n] - chunked[:n]).max()), 1e-6)


class PickerTest(unittest.TestCase):
    def test_causal_picker_agrees_with_offline(self) -> None:
        acts = np.zeros(200, dtype=np.float32)
        for at, level in ((40, 0.8), (90, 0.5), (91, 0.55), (150, 0.9)):
            acts[at] = level
        online = []
        picker = Picker([0.22, 0.24, 0.32, 0.22])   # 与离线对照用同一组门限
        for frame in range(acts.size):
            online += [(h.timestamp_ms, h.kind) for h in picker.feed(frame, [acts[frame]] * 4)]
        offline = [i * 10.0 for i, _ in pick_peaks(acts, 0.22)]
        kicks = [t for t, kind in online if kind == "kick"]
        self.assertEqual(kicks, offline)          # 四类共用同一峰选逻辑，这里只看 kick

    def test_silence_produces_no_hits(self) -> None:
        picker = Picker([0.22, 0.24, 0.32, 0.22])
        hits = []
        for frame in range(200):
            hits += picker.feed(frame, [0.0, 0.0, 0.0, 0.0])
        self.assertEqual(hits, [])


class AgcTest(unittest.TestCase):
    def test_quiet_input_is_boosted_to_reference(self) -> None:
        from motion.adtof.stream import AGC_TARGET, Agc

        rng = np.random.default_rng(1)
        loud = (rng.standard_normal(SR) * 0.17).astype(np.float32)
        quiet = (loud * 0.063).astype(np.float32)          # -24 dB
        agc_loud, agc_quiet = Agc(), Agc()
        out_loud = np.concatenate([agc_loud.apply(loud[i:i + 1024])
                                   for i in range(0, loud.size, 1024)])
        out_quiet = np.concatenate([agc_quiet.apply(quiet[i:i + 1024])
                                    for i in range(0, quiet.size, 1024)])
        rms_loud = float(np.sqrt(np.mean(out_loud ** 2)))
        rms_quiet = float(np.sqrt(np.mean(out_quiet ** 2)))
        self.assertAlmostEqual(rms_loud, AGC_TARGET, delta=AGC_TARGET * 0.15)
        self.assertAlmostEqual(rms_quiet, rms_loud, delta=rms_loud * 0.1)

    def test_silence_is_not_amplified(self) -> None:
        from motion.adtof.stream import Agc

        agc = Agc()
        out = np.concatenate([agc.apply(np.zeros(1024, dtype=np.float32)) for _ in range(20)])
        self.assertEqual(float(np.abs(out).max()), 0.0)


class _FakeFeed:
    """最小 feed 桩：drain() 返回四类事件，验证 4 类脉冲进 Features。"""

    def __init__(self) -> None:
        self.thresholds = (0.22, 0.24, 0.32, 0.22)
        self.last_frame_acts = (0.5, 0.4, 0.3, 0.6)
        self._events = [
            OnsetEvent("kick", 100.0, 0.9, 0.8, 0.22),
            OnsetEvent("snare", 100.0, 0.7, 0.6, 0.24),
            OnsetEvent("tom", 100.0, 0.5, 0.5, 0.32),
            OnsetEvent("hat", 100.0, 0.4, 0.4, 0.22),
        ]

    def drain(self) -> list[OnsetEvent]:
        out, self._events = self._events, []
        return out

    def to_mono(self, event: OnsetEvent) -> float:
        return event.timestamp_ms / 1000.0

    def to_mono_ms(self, ts: float) -> float:
        return ts / 1000.0


class EngineTest(unittest.TestCase):
    def test_near_miss_reports_below_threshold_peak(self) -> None:
        """近失遥测：接近门限但没触发的峰要留下 act/thr，便于判断软击打。"""
        picker = Picker([0.30, 0.32, 0.36, 0.22])
        acts = np.zeros(120, dtype=np.float32)
        acts[50:54] = (0.20, 0.26, 0.24, 0.18)      # 峰值 0.26 低于 0.30
        for frame in range(acts.size):
            picker.feed(frame, [acts[frame]] * 4)
        near = picker.drain_near()
        self.assertTrue(any(kind == "kick" for kind, *_ in near))
        kick_near = next(item for item in near if item[0] == "kick")   # (kind, frame, act, proc, thr)
        self.assertAlmostEqual(kick_near[2], 0.26, delta=0.02)          # act = 峰激活
        self.assertLess(kick_near[3], kick_near[4])                     # proc < thr
        self.assertEqual(picker.drain_near(), [])   # 取走即清空

    def test_near_ratio_strictly_below_one(self) -> None:
        """口径锁死：倍率 proc/thr ∈ [0.5, 1.0)，且已触发事件邻帧不得进近失。"""
        picker = Picker([0.25, 0.27, 0.36, 0.22])
        acts = np.zeros(300, dtype=np.float32)
        acts[40:44] = (0.16, 0.20, 0.17, 0.10)      # 谷底峰 0.20 → 近失（0.8×）
        acts[150:154] = (0.30, 0.42, 0.36, 0.20)    # 过门限 → 触发，邻帧不许再记 near
        hits, near = [], []
        for frame in range(acts.size):
            hits += picker.feed(frame, [acts[frame]] * 4)
            near += picker.drain_near()
        kicks = [hit for hit in hits if hit.kind == "kick"]
        self.assertEqual(len(kicks), 1)
        kick_near = [item for item in near if item[0] == "kick"]
        self.assertTrue(kick_near)
        for _kind, frame, _act, proc, thr in kick_near:
            self.assertGreaterEqual(proc / thr, 0.5)
            self.assertLess(proc, thr)                              # 倍率严格 < 1.0
            self.assertGreater(abs(frame * 10.0 - kicks[0].timestamp_ms), 35.0)

    def test_four_classes_reach_features(self) -> None:
        engine = OnsetEngine()
        engine.bind(_FakeFeed())
        frame = np.zeros(480, dtype=np.float32)
        feats = engine.feed(frame, 1.0)
        self.assertIsInstance(feats, Features)
        self.assertGreater(feats.kick, 0.0)
        self.assertGreater(feats.snare, 0.0)
        self.assertGreater(feats.tom, 0.0)
        self.assertGreater(feats.hat, 0.0)
        self.assertEqual(len(feats.events), 4)
        self.assertEqual({e.drum_class for e in feats.events}, {"kick", "snare", "tom", "hat"})

    def test_bind_without_detector_is_safe(self) -> None:
        """rt 引擎专属的可选属性缺失时不应抛异常（adtof feed 没有 detector）。"""
        engine = OnsetEngine()
        engine.bind(_FakeFeed())          # 没有 .detector / .drain_rejects
        self.assertEqual(engine.snapshot().seq, 0)


@unittest.skipUnless(_have_runtime(), "缺少 ADTOF ONNX 权重或 onnxruntime")
class StreamTest(unittest.TestCase):
    def test_stream_emits_lookahead_delayed_frames(self) -> None:
        from motion.adtof.stream import AdtofStream

        stream = AdtofStream(step=2, lookahead=4)
        stream.warmup()
        rng = np.random.default_rng(2)
        audio = (rng.standard_normal(SR * 3) * 0.1).astype(np.float32)
        frames = []
        for i in range(0, audio.size, 4096):
            frames += [(f, a.shape[0]) for f, a in stream.push(audio[i:i + 4096])]
        # 滑窗填满(206) + 前瞻(4) 之后才开始产出，且每 step 帧才推理一次
        self.assertGreater(len(frames), 60)
        self.assertTrue(all(width == 4 for _f, width in frames))
        self.assertEqual([f for f, _ in frames], sorted(f for f, _ in frames))
        self.assertLessEqual(frames[0][0], stream.window + stream.lookahead)


if __name__ == "__main__":
    unittest.main()
