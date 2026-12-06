"""MusicRuntime：无元数据时麦克风锁拍进入音乐态、[META] 日志。"""
import contextlib
import io
import unittest

from motion.audio_dsp import Features
from music.loop import MusicRuntime
from music.metadata import Playback, PlaybackWorker


def _runtime() -> MusicRuntime:
    runtime = object.__new__(MusicRuntime)  # 跳过 worker/线程，只测纯逻辑
    runtime.mic_music = False
    runtime._mic_since = None
    runtime._last_meta = ""
    runtime.preset_name = "indie"
    runtime._next_beat = 0.0
    return runtime


class _Groove:
    def __init__(self, locked=True, confidence=0.5):
        self.locked = locked
        self.confidence = confidence
        self.bpm = 0.0


class BeatLogTest(unittest.TestCase):
    def _beat(self, runtime, features, now):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            runtime._beat_log(features, now)
        return [line for line in buf.getvalue().splitlines() if line.startswith("[BEAT]")]

    def test_prints_all_triggered_channels(self):
        feat = Features(1, 0.2, 0.0, 1.2, False, 0.80, 0.55, 0.42, 0.61)
        self.assertEqual(self._beat(_runtime(), feat, 1.0),
                         ["[BEAT] kick 0.55 tom 0.61 snare 0.80 hihat 0.42"])

    def test_throttles_and_skips_weak_or_paused(self):
        runtime = _runtime()
        quiet = Features(1, 0.2, 0.0, 1.2, False, 0.10, 0.10, 0.10, 0.10)
        loud = Features(2, 0.2, 0.0, 1.2, False, 0.9, 0.9, 0.9, 0.9)
        paused = Features(3, 0.0, 0.0, 1.0, True, 0.9, 0.9, 0.9, 0.9)
        self.assertEqual(self._beat(runtime, quiet, 1.0), [])
        self.assertEqual(self._beat(runtime, paused, 1.0), [])
        self.assertEqual(len(self._beat(runtime, loud, 1.0)), 1)
        self.assertEqual(self._beat(runtime, loud, 1.05), [])   # 150ms 节流


class MicMusicTest(unittest.TestCase):
    def setUp(self):
        self.features = Features(1, 0.05, 0.2, 1.0, False)

    def test_three_seconds_of_lock_enables_mic_music(self):
        runtime, groove = _runtime(), _Groove()
        with contextlib.redirect_stdout(io.StringIO()):
            runtime._update_mic_music(None, self.features, groove, 0.0)
            runtime._update_mic_music(None, self.features, groove, 2.9)
            self.assertFalse(runtime.mic_music)
            runtime._update_mic_music(None, self.features, groove, 3.0)
        self.assertTrue(runtime.mic_music)

    def test_low_confidence_or_pause_does_not_enter(self):
        runtime = _runtime()
        with contextlib.redirect_stdout(io.StringIO()):
            runtime._update_mic_music(None, self.features, _Groove(confidence=0.2), 0.0)
            runtime._update_mic_music(None, self.features, _Groove(confidence=0.2), 5.0)
        self.assertFalse(runtime.mic_music)
        paused = Features(2, 0.0, 0.0, 1.0, True)
        with contextlib.redirect_stdout(io.StringIO()):
            runtime._update_mic_music(None, paused, _Groove(True, 0.9), 6.0)
        self.assertFalse(runtime.mic_music)
        self.assertIsNone(runtime._mic_since)

    def test_metadata_present_disables_mic_music(self):
        runtime = _runtime()
        runtime.mic_music = True
        runtime._update_mic_music(Playback("A", "B", "C", True), self.features, _Groove(), 9.0)
        self.assertFalse(runtime.mic_music)


class MetaLogTest(unittest.TestCase):
    def test_track_change_logged_once(self):
        runtime = _runtime()
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            runtime._track_meta(Playback("Town & Country", "Artist", "Album", True))
            runtime._track_meta(Playback("Town & Country", "Artist", "Album", True))
        self.assertEqual(buffer.getvalue().count("[META] 检测到播放"), 1)
        self.assertIn("Town & Country - Artist (playing)", buffer.getvalue())
        with contextlib.redirect_stdout(buffer):
            runtime._track_meta(Playback("Next", "Artist", "Album", False))
        self.assertIn("Next - Artist (paused)", buffer.getvalue())

    def test_worker_start_prints_source(self):
        worker = PlaybackWorker(object(), poll_sec=0.5)
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            worker.start()
            worker.stop()
        self.assertIn("[META] 元数据轮询已启动 source=applescript", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
