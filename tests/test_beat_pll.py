"""BeatPLL 锁相拍点预测器：锁定速度 / 漂移跟踪 / 切分抗扰 / 漏拍保持 / 重置。"""
import unittest

from motion.beat_pll import LOCK_CONF, MIN_BPM, BeatPLL, lead_ms, set_lead_ms


def _stream(pll: BeatPLL, start: float, period: float, beats: int,
            offset: float = 0.0) -> float:
    """按周期喂 beat 事件，返回最后一拍之后的时刻。"""
    t = start
    for _ in range(beats):
        pll.update(t + offset)
        pll.note("kick", t + offset)
        t += period
    return t


class LockTest(unittest.TestCase):
    def test_locks_within_a_few_beats(self) -> None:
        """稳拍 120 BPM：3 拍内锁定，BPM 误差 <1。"""
        pll = BeatPLL()
        t = _stream(pll, 10.0, 0.5, 3)
        self.assertTrue(pll.locked)
        self.assertLess(abs(pll.bpm - 120.0), 1.0)
        self.assertGreater(pll.next_beat_time, t - 0.5 - 1e-6)

    def test_prior_bpm_speeds_up_lock(self) -> None:
        """元数据先验：冷启动直接拿周期，一拍就能锁定。"""
        pll = BeatPLL()
        pll.set_prior(126.0)
        self.assertAlmostEqual(pll.period, 60.0 / 126.0, places=4)
        t = 20.0
        for _ in range(2):
            pll.update(t)
            pll.note("snare", t)
            t += pll.period
        self.assertTrue(pll.locked)
        self.assertLess(abs(pll.bpm - 126.0), 1.5)

    def test_period_clamped_to_bpm_range(self) -> None:
        pll = BeatPLL()
        pll.set_prior(40.0)          # 20 BPM → 折叠进 60–180
        self.assertGreaterEqual(pll.bpm, MIN_BPM)
        self.assertLessEqual(pll.bpm, 180.0)

    def test_tracks_five_percent_drift(self) -> None:
        """120 → 126 BPM（+5%）漂移：跟住，误差 <2 BPM。"""
        pll = BeatPLL()
        t = _stream(pll, 0.0, 0.5, 12)
        t = _stream(pll, t, 60.0 / 126.0, 16)
        self.assertTrue(pll.locked)
        self.assertLess(abs(pll.bpm - 126.0), 2.0)

    def test_sixteenth_notes_ignored(self) -> None:
        """16 分切分（±25% 拍长）不参与修正：相位不被拽走。"""
        pll = BeatPLL()
        t = _stream(pll, 0.0, 0.5, 8)
        before = (pll.period, pll.next_beat_time)
        off = t + 0.125              # 半拍处的 16 分音符
        self.assertFalse(pll.note("snare", off))
        self.assertFalse(pll.note("kick", off + 0.001))
        self.assertEqual((pll.period, pll.next_beat_time), before)

    def test_missed_beats_keep_clock(self) -> None:
        """漏 2 拍：时钟继续自走，仍然锁定且拍点按周期推进。"""
        pll = BeatPLL()
        t = _stream(pll, 0.0, 0.5, 8)
        nxt = pll.next_beat_time
        pll.update(t + 1.0)
        self.assertTrue(pll.locked)
        self.assertGreater(pll.next_beat_time, nxt)

    def test_releases_after_two_seconds_silence(self) -> None:
        """静音 2 s 平滑释放：不再锁定，置信度归零。"""
        pll = BeatPLL()
        t = _stream(pll, 0.0, 0.5, 8)
        self.assertTrue(pll.locked)
        pll.update(t + 0.4)
        pll.update(t + 2.6)
        pll.update(t + 3.2)
        self.assertFalse(pll.locked)
        self.assertLess(pll.conf, LOCK_CONF)

    def test_reset_clears_lock(self) -> None:
        pll = BeatPLL()
        _stream(pll, 0.0, 0.5, 8)
        pll.reset()
        self.assertFalse(pll.locked)
        self.assertEqual(pll.next_beat_time, 0.0)

    def test_parity_tracks_kick_and_snare_slots(self) -> None:
        """奇偶拍态：kick 拍 → snare 拍 交替。"""
        pll = BeatPLL()
        t = 0.0
        kinds = []
        for i in range(6):
            kind = "kick" if i % 2 == 0 else "snare"
            pll.update(t)
            pll.note(kind, t)
            pll.update(t + 0.01)
            kinds.append(pll.beat_kind)
            t += 0.5
        self.assertIn("kick", kinds)
        self.assertIn("snare", kinds)


class LeadTest(unittest.TestCase):
    def test_lead_clamped_and_live(self) -> None:
        original = lead_ms()
        try:
            self.assertEqual(set_lead_ms(-50.0), 0.0)
            self.assertEqual(set_lead_ms(999.0), 300.0)
            self.assertEqual(set_lead_ms(150.0), 150.0)
            self.assertEqual(lead_ms(), 150.0)
        finally:
            set_lead_ms(original)


if __name__ == "__main__":
    unittest.main()
