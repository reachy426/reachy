"""实时因果 Kick/Snare 检测器：静音无误触、纯 kick 不报 snare、纯 hihat 不报 snare、
不应期防连击、响度突变自适应、块大小无关、单帧耗时。"""
import time
import unittest

import numpy as np

from motion.rt_dsp import KickSnareDetector, OnsetConfig, RingBuffer, RtOnsetFeed

RATE = 48000


def _kick(dur: float, amp: float = 0.9, bpm: float = 120.0) -> np.ndarray:
    """60 Hz 下扫脉冲（无宽带 click），即验收用「纯 Kick」。"""
    n, per = int(RATE * dur), int(RATE * 60.0 / bpm)
    out = np.zeros(n, dtype=np.float32)
    t = np.arange(int(RATE * 0.25))
    freq = 60.0 * (1.0 - 0.55 * t / t.size)
    body = np.sin(2 * np.pi * np.cumsum(freq) / RATE) * np.exp(-t / (RATE * 0.035))
    for start in range(0, n, per):
        size = min(t.size, n - start)
        out[start:start + size] += body[:size] * amp
    return out


def _kick_click(dur: float, amp: float = 0.9, bpm: float = 120.0) -> np.ndarray:
    """真实底鼓：60 Hz 下扫主体 + 3 kHz 带限锤头（任何真实录音都有）。"""
    n, per = int(RATE * dur), int(RATE * 60.0 / bpm)
    out = np.zeros(n, dtype=np.float32)
    t = np.arange(int(RATE * 0.25))
    freq = 60.0 * (1.0 - 0.55 * t / t.size)
    body = np.sin(2 * np.pi * np.cumsum(freq) / RATE) * np.exp(-t / (RATE * 0.035))
    rng = np.random.default_rng(11)
    spec = np.fft.rfft(rng.standard_normal(t.size))
    freq = np.fft.rfftfreq(t.size, 1.0 / RATE)
    spec[(freq < 1800.0) | (freq > 5000.0)] = 0.0            # 真实锤头：1.8–5kHz 带限
    click = np.fft.irfft(spec, t.size)
    click /= max(1e-9, float(np.abs(click).max()))
    hit = (body + 0.3 * click * np.exp(-t / (RATE * 0.004))) * amp
    for start in range(0, n, per):
        size = min(t.size, n - start)
        out[start:start + size] += hit[:size]
    return out


def _snare(dur: float, amp: float = 0.8, bpm: float = 120.0) -> np.ndarray:
    """200 Hz 鼓腔 + 宽带上段噪声响弦。"""
    rng = np.random.default_rng(1)
    n, per = int(RATE * dur), int(RATE * 60.0 / bpm)
    out = np.zeros(n, dtype=np.float32)
    t = np.arange(int(RATE * 0.15))
    body = np.sin(2 * np.pi * 200 * t / RATE) * np.exp(-t / (RATE * 0.03))
    wire = rng.standard_normal(t.size)
    wire -= np.convolve(wire, np.ones(8) / 8, "same")
    wire *= np.exp(-t / (RATE * 0.05))
    hit = (body * 0.8 + wire * 0.5) * amp
    for start in range(0, n, per):
        size = min(t.size, n - start)
        out[start:start + size] += hit[:size]
    return out.astype(np.float32)


def _hihat(dur: float, amp: float = 0.7, bpm: float = 240.0) -> np.ndarray:
    """只有高频噪声：不得被当成军鼓。"""
    rng = np.random.default_rng(2)
    n, per = int(RATE * dur), int(RATE * 60.0 / bpm)
    out = np.zeros(n, dtype=np.float32)
    t = np.arange(int(RATE * 0.06))
    noise = rng.standard_normal(t.size)
    noise -= np.convolve(noise, np.ones(4) / 4, "same")
    hit = np.diff(np.concatenate(([0.0], noise))) * np.exp(-t / (RATE * 0.015)) * amp * 0.5
    for start in range(0, n, per):
        size = min(t.size, n - start)
        out[start:start + size] += hit[:size]
    return out


def _run(pcm: np.ndarray, block: int = 512, detector=None):
    det = detector or KickSnareDetector()
    events = []
    for start in range(0, pcm.size, block):
        events.extend(det.feed(pcm[start:start + block]))
    return events


class OnsetTest(unittest.TestCase):
    def test_silence_is_quiet(self) -> None:
        self.assertEqual(_run(np.zeros(RATE * 2, dtype=np.float32)), [])

    def test_pure_kick_no_snare(self) -> None:
        """规范用例：无锤头的 60 Hz 下扫脉冲不得被判成 snare。"""
        events = _run(_kick(2.0))
        self.assertEqual([e for e in events if e.kind == "snare"], [])

    def test_real_kick_detected(self) -> None:
        """真实底鼓（带锤头 click）必须检出，且不得判成 snare。"""
        events = _run(_kick_click(3.0))
        kinds = [e.kind for e in events]
        self.assertGreaterEqual(kinds.count("kick"), 4)
        self.assertEqual(kinds.count("snare"), 0)

    def test_hihat_no_snare(self) -> None:
        self.assertEqual([e for e in _run(_hihat(2.0)) if e.kind == "snare"], [])

    def test_snare_detected(self) -> None:
        events = _run(_snare(2.0))
        self.assertGreaterEqual(sum(1 for e in events if e.kind == "snare"), 3)
        self.assertEqual(sum(1 for e in events if e.kind == "kick"), 0)

    def test_refractory_blocks_double_hit(self) -> None:
        def pair(gap_s: float) -> np.ndarray:
            hit = _kick_click(0.25)           # 单记脉冲（含锤头）
            out = np.zeros(int(RATE * 1.2), dtype=np.float32)
            lead = int(0.2 * RATE)            # 越过 85ms 冷启动窗
            out[lead:lead + hit.size] += hit
            start = lead + int(gap_s * RATE)
            out[start:start + hit.size] += hit * 0.9
            return out

        self.assertEqual(sum(1 for e in _run(pair(0.04)) if e.kind == "kick"), 1)
        self.assertEqual(sum(1 for e in _run(pair(0.30)) if e.kind == "kick"), 2)

    def test_loudness_jump_adapts(self) -> None:
        pcm = np.concatenate([_kick_click(2.0, amp=0.05), _kick_click(2.0, amp=0.9)])
        kicks = [e for e in _run(pcm) if e.kind == "kick"]
        quiet = [e for e in kicks if e.timestamp_ms < 2000.0]
        loud = [e for e in kicks if e.timestamp_ms >= 2000.0]
        self.assertGreaterEqual(len(quiet), 2)   # 小音量段照样检出
        self.assertGreaterEqual(len(loud), 3)    # 突然变大后不哑火

    def test_activation_scale_parity(self) -> None:
        """P1：kick 4 bin / snare √(7·180) bin，归一后两条激活轴必须同量级。"""
        noise = (np.random.default_rng(9).standard_normal(RATE * 2) * 0.01).astype(np.float32)
        det = KickSnareDetector()
        det.enable_trace(True)
        for start in range(0, noise.size, 512):
            det.feed(noise[start:start + 512])
        trace = np.asarray(det.trace)
        kick, snare = float(trace[:, 1].max()), float(trace[:, 2].max())
        self.assertGreater(kick, 0.0)
        self.assertGreater(snare, 0.0)
        self.assertLess(max(kick, snare) / min(kick, snare), 4.0)   # 未归一前约 8× 差距

    def test_no_burst_on_decaying_tail(self) -> None:
        """P2：迟滞重武装 —— 长尾军鼓只应报一记，不得连串。"""
        hit = _snare(0.25)                    # 单记（响弦尾音 ≈ 100ms）
        pcm = np.zeros(int(RATE * 1.2), dtype=np.float32)
        lead = int(0.2 * RATE)
        pcm[lead:lead + hit.size] += hit
        snares = [e for e in _run(pcm) if e.kind == "snare"]
        self.assertEqual(len(snares), 1)

    def test_block_size_invariant(self) -> None:
        pcm = _kick_click(1.5) + _snare(1.5) * 0.6
        whole = _run(pcm, block=512)
        single = _run(pcm, block=37)             # 离线/实时不同块长必须同一条代码路径
        self.assertEqual([(e.kind, round(e.timestamp_ms)) for e in whole],
                         [(e.kind, round(e.timestamp_ms)) for e in single])

    def test_frame_cost_under_budget(self) -> None:
        det = KickSnareDetector()
        pcm = _kick_click(3.0) + _snare(3.0) * 0.5
        costs = []
        for start in range(0, pcm.size, 512):
            det.feed(pcm[start:start + 512])
            costs.append(det.last_frame_ms)
        self.assertLess(float(np.percentile(costs, 99)), 1.0)   # P99 < 1 ms/frame


class CalibrationTest(unittest.TestCase):
    def test_kick_band_found_from_signal(self) -> None:
        """P1：低频 45Hz 的 kick 应把 kick 带自校准到它附近（不依赖流派标签）。"""
        n, per = int(RATE * 4.0), int(RATE * 0.5)
        pcm = np.zeros(n, dtype=np.float32)
        t = np.arange(int(RATE * 0.25))
        body = np.sin(2 * np.pi * np.cumsum(45.0 * (1 - 0.3 * t / t.size)) / RATE)
        body *= np.exp(-t / (RATE * 0.035))
        for start in range(0, n, per):
            size = min(t.size, n - start)
            pcm[start:start + size] += body[:size] * 0.9
        det = KickSnareDetector(OnsetConfig(autocal=True, calib_frames=600))
        for start in range(0, pcm.size, 512):
            det.feed(pcm[start:start + 512])
        lo, hi = det.cfg.kick_band
        self.assertTrue(det.calibrator.done)
        self.assertIn("kick_band", det.calibrator.applied)
        self.assertLess(abs((lo + hi) / 2 - 45.0), 25.0)


class RejectTelemetryTest(unittest.TestCase):
    def test_near_miss_records_reason_and_diag(self) -> None:
        """P0：被拒的局部极大值要带原因与门控诊断，才能解释 FN。"""
        det = KickSnareDetector()
        det.track_rejects = True
        det.feed((_kick(1.5) * 0.1).astype(np.float32))   # 力度不足：局部极大但过不了门限
        self.assertTrue(det.rejects, "应当记录近失")
        kind, _at_ms, reason, raw, thr, diag = det.rejects[-1]
        self.assertIn(kind, ("kick", "snare"))
        self.assertIn(reason, ("below", "refractory", "unarmed", "shadow"))
        self.assertGreater(raw, 0.0)
        self.assertGreater(thr, 0.0)          # 冷启动窗口的记录已被过滤
        self.assertEqual(len(diag), 9)        # DIAG_KEYS：d_kick…g_snare

    def test_reject_off_by_default(self) -> None:
        hit = _kick(0.25)
        pcm = np.zeros(int(RATE * 1.2), dtype=np.float32)
        lead = int(0.2 * RATE)
        pcm[lead:lead + hit.size] += hit
        pcm[lead + int(0.04 * RATE):lead + int(0.04 * RATE) + hit.size] += hit * 0.9
        det = KickSnareDetector()
        det.feed(pcm)
        self.assertFalse(det.rejects)


class FeedTest(unittest.TestCase):
    def test_thread_feed_and_drain(self) -> None:
        pcm = _kick_click(1.5)
        feed = RtOnsetFeed()
        feed.start()
        try:
            for start in range(0, pcm.size, 512):
                feed.push(pcm[start:start + 512])
                time.sleep(0.002)               # 模拟实时到达节奏
            time.sleep(0.2)
            events = feed.drain()
            self.assertEqual(feed.dropped, 0)   # 环足够大：不丢样本
            self.assertTrue(any(e.kind == "kick" for e in events))
            self.assertEqual(feed.drain(), [])
        finally:
            feed.stop()


class DebugBusTest(unittest.TestCase):
    def test_rt_publishes_two_band_frames(self) -> None:
        from motion import drum_debug_bus as debug
        from motion.onset_engine import OnsetEngine

        debug.ACTIVE = True
        try:
            feed, engine = RtOnsetFeed(), OnsetEngine()
            engine.bind(feed)
            feed.start()
            for start in range(0, int(RATE * 1.2), 512):
                feed.push(_kick(1.2)[start:start + 512])
                time.sleep(0.0015)
            time.sleep(0.15)
            now = 1.0
            for _ in range(3):
                engine.feed(np.zeros(480, dtype=np.float32), now)
                now += 0.03
            frame = debug.bus.latest()
            self.assertIsNotNone(frame)
            self.assertEqual(len(frame.flux), 2)          # O_kick / O_snare 双带轴
            self.assertEqual(len(frame.floor), 2)
            self.assertEqual(len(frame.diag), 10)         # 7 门控因子 + 两条 ARM + w_dom
            self.assertTrue(all(0.0 <= v <= 1.0 for v in frame.score))
            self.assertTrue(debug.bus.events)             # 命中写进标注事件流
            feed.stop()
        finally:
            debug.ACTIVE = False
            debug.bus.reset()


class RingTest(unittest.TestCase):
    def test_wraps_and_keeps_order(self) -> None:
        ring = RingBuffer(8)
        self.assertEqual(ring.write(np.arange(6, dtype=np.float32)), 6)
        out = np.zeros(4, dtype=np.float32)
        self.assertEqual(ring.read_into(out), 4)
        self.assertEqual(out.tolist(), [0.0, 1.0, 2.0, 3.0])
        self.assertEqual(ring.write(np.arange(6, dtype=np.float32)), 6)  # 绕回
        out = np.zeros(8, dtype=np.float32)
        self.assertEqual(ring.read_into(out), 8)
        self.assertEqual(out.tolist(), [4.0, 5.0, 0.0, 1.0, 2.0, 3.0, 4.0, 5.0])

    def test_overflow_drops_without_blocking(self) -> None:
        ring = RingBuffer(4)
        self.assertEqual(ring.write(np.arange(9, dtype=np.float32)), 4)
        self.assertEqual(len(ring), 4)


if __name__ == "__main__":
    unittest.main()
