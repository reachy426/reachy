"""元数据轮询：暂停降频、播放恢复、主动刷新唤醒。"""
import threading
import time
import unittest

from music.metadata import Playback, PlaybackWorker, request_refresh


class _Source:
    def __init__(self, playing=True):
        self.playing = playing
        self.calls = 0

    def poll(self):
        self.calls += 1
        return Playback("Song", "Artist", "Album", self.playing)


class IntervalTest(unittest.TestCase):
    def test_paused_backs_off_and_playing_is_fast(self):
        worker = PlaybackWorker(_Source(playing=False), poll_sec=0.5,
                                interval_fn=lambda pb: 8.0 if pb is None or not pb.is_playing else 3.0)
        worker.start()
        self.addCleanup(worker.stop)
        deadline = time.monotonic() + 3
        while worker.snapshot() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertAlmostEqual(worker.poll_sec, 8.0)
        snapshot = worker.snapshot()
        assert snapshot is not None
        self.assertFalse(snapshot.is_playing)

    def test_refresh_wakes_worker_immediately(self):
        worker = PlaybackWorker(_Source(), poll_sec=30)  # 正常要等 30s
        worker.start()
        self.addCleanup(worker.stop)
        started = time.monotonic()
        request_refresh()
        deadline = time.monotonic() + 2
        while worker.snapshot() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertIsNotNone(worker.snapshot())
        self.assertLess(time.monotonic() - started, 2.0)

    def test_stop_joins_thread(self):
        worker = PlaybackWorker(_Source(), poll_sec=30)
        worker.start()
        loaded = threading.active_count()
        worker.stop()
        self.assertLessEqual(threading.active_count(), loaded)


if __name__ == "__main__":
    unittest.main()
