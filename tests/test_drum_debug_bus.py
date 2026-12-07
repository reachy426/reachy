"""调试总线：环形缓冲、±200ms 特征窗、元数据时钟插值、JSONL 落盘与 legacy 映射。"""
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import numpy as np

from motion import drum_debug_bus as debug
from motion.audio_dsp import AudioDsp
from motion.drum_debug_server import Session
from motion.drums import DrumEngine

RATE = 16000
FRAME = 480
QUIET = np.zeros(FRAME, dtype=np.float32)


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self._orig = debug.ACTIVE
        debug.ACTIVE = True
        debug.bus.reset()
        debug.bus.meta = debug.Meta()

    def tearDown(self) -> None:
        debug.ACTIVE = self._orig
        debug.bus.reset()
        debug.bus._calibrator = None

    def _last(self) -> debug.Frame:
        frame = debug.bus.latest()
        self.assertIsNotNone(frame)
        assert frame is not None
        return frame

    @staticmethod
    def _push(now: float, flux: float = 0.1, fired: dict | None = None) -> None:
        debug.bus.publish(now, 0.02, (flux,) * 12, (0.0,) * 12, (0.3,) * 12,
                          (0.1, 0.2, 0.3, 0.4), fired or {})


class TestRingBuffer(_Base):
    def test_capacity_and_order(self) -> None:
        for i in range(debug.CAPACITY + 50):
            self._push(i * 0.01)
        self.assertEqual(len(debug.bus.frames), debug.CAPACITY)
        stamps = [frame.t for frame in debug.bus.frames]
        self.assertEqual(stamps, sorted(stamps))
        self.assertAlmostEqual(self._last().t, (debug.CAPACITY + 49) * 0.01)

    def test_window_is_plus_minus_200ms(self) -> None:
        for i in range(100):
            self._push(i * 0.01)
        mid = 0.5
        got = [frame.t for frame in debug.bus.window(mid)]
        self.assertTrue(got)
        self.assertGreaterEqual(min(got), mid - 0.2 - 1e-9)
        self.assertLessEqual(max(got), mid + 0.2 + 1e-9)
        self.assertIn(round(mid, 2), [round(t, 2) for t in got])

    def test_since_returns_tail(self) -> None:
        for i in range(10):
            self._push(i * 0.01)
        self.assertEqual([frame.t for frame in debug.bus.since(0.04)], [0.05, 0.06, 0.07, 0.08, 0.09])

    def test_fired_events_recorded(self) -> None:
        self._push(1.0, fired={"kick": 0.8, "hat": 0.0})
        self.assertEqual(list(debug.bus.events)[-1]["drum"], "kick")
        self.assertAlmostEqual(list(debug.bus.events)[-1]["velocity"], 0.8)


class TestInactive(_Base):
    def test_publish_noop_when_off(self) -> None:
        debug.ACTIVE = False
        self._push(1.0)
        debug.bus.publish_meta(None)
        self.assertEqual(len(debug.bus.frames), 0)
        self.assertEqual(debug.bus.meta.name, "")


class TestClock(_Base):
    def test_playing_advances_and_pauses(self) -> None:
        play = replace(_playback(), is_playing=True)
        debug.bus.publish_meta(play, now=10.0)
        self.assertAlmostEqual(debug.bus.position_ms(11.0), 42_000 + 1000, delta=5)
        debug.bus.publish_meta(replace(play, is_playing=False, progress_ms=43_000), now=11.0)
        self.assertAlmostEqual(debug.bus.position_ms(14.0), 43_000, delta=50)
        self.assertEqual(debug.bus.clock(11.0)[:5], "00:43")

    def test_zero_progress_keeps_interpolating(self) -> None:
        """AppleScript 源不带进度（progress=0），不能拿 0 去重锚。"""
        play = replace(_playback(), is_playing=True, progress_ms=0)
        debug.bus.publish_meta(play, now=10.0)
        debug.bus.publish_meta(play, now=13.0)
        self.assertAlmostEqual(debug.bus.position_ms(14.0), 4000, delta=10)

    def test_calibrate_shifts_anchor(self) -> None:
        play = replace(_playback(), is_playing=True)
        debug.bus.publish_meta(play, now=10.0)
        debug.bus.calibrate(60_000, now=12.0)
        self.assertAlmostEqual(debug.bus.position_ms(12.0), 60_000, delta=5)
        self.assertEqual(debug.bus.clock(12.0), "01:00.0")

    def test_duration_clamp(self) -> None:
        play = replace(_playback(), is_playing=True, progress_ms=299_000, duration_ms=300_000)
        debug.bus.publish_meta(play, now=5.0)
        self.assertEqual(debug.bus.position_ms(20.0), 300_000)


class TestAnnotate(_Base):
    def test_record_has_window_and_meta(self) -> None:
        for i in range(100):
            self._push(10.0 + i * 0.01)
        debug.bus.publish_meta(replace(_playback(), is_playing=True), preset="edm",
                               mother="edm", bpm=128.0, now=11.0)
        with tempfile.TemporaryDirectory() as tmp:
            session = Session(Path(tmp) / "ann.jsonl")
            record = session.add("FN", "kick", 10.5)
            session.flush(record)
            session.flush({"id": "x", "kind": "UNDO"})
            lines = (Path(tmp) / "ann.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        saved = json.loads(lines[0])
        self.assertEqual((saved["kind"], saved["drum"]), ("FN", "kick"))
        self.assertEqual(saved["meta"]["name"], "Song")
        self.assertEqual(saved["meta"]["preset"], "edm")
        self.assertTrue(saved["frames"])
        self.assertEqual(saved["clock"][2], ":")
        self.assertTrue(all("t" in frame and "score" in frame for frame in saved["frames"]))

    def test_drop_removes_item(self) -> None:
        session = Session(Path(tempfile.gettempdir()) / "unused.jsonl")
        record = session.add("FP", "hat", 1.0)
        self.assertTrue(session.drop(record["id"]))
        self.assertFalse(session.drop(record["id"]))
        self.assertEqual(session.items, [])


class TestEngineHooks(_Base):
    def test_v2_publishes_frames(self) -> None:
        engine = DrumEngine(RATE)
        for i in range(5):
            engine.feed(QUIET, i * 0.01)
        self.assertEqual(len(debug.bus.frames), 5)
        self.assertEqual(len(self._last().flux), 12)

    def test_legacy_maps_six_bands_onto_twelve(self) -> None:
        dsp = AudioDsp(engine="legacy")
        for i in range(5):
            dsp.feed(QUIET, i * 0.01)
        self.assertEqual(len(debug.bus.frames), 5)
        frame = self._last()
        self.assertEqual(len(frame.flux), 12)
        self.assertEqual([frame.flux[i] for i in (6, 7, 11)], [0.0, 0.0, 0.0])
        self.assertEqual(frame.floor, (0.0,) * 12)

    def test_off_writes_nothing(self) -> None:
        debug.ACTIVE = False
        engine = DrumEngine(RATE)
        for i in range(3):
            engine.feed(QUIET, i * 0.01)
        self.assertEqual(len(debug.bus.frames), 0)


def _playback():
    from music.metadata import Playback

    return Playback(name="Song", artist="Artist", album="Album", is_playing=False,
                    progress_ms=42_000, duration_ms=200_000)


if __name__ == "__main__":
    unittest.main()
