"""Only the owned Tap and its DSP feed are stopped."""
import subprocess
import unittest
from unittest import mock

from music import tap


class _Proc:
    def __init__(self, timeout_times: int = 0) -> None:
        self.pid = 4242
        self.waits: list[float | None] = []
        self.terminated = self.killed = False
        self._timeouts = timeout_times
        self._alive = True

    def poll(self):
        return None if self._alive else 0

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.killed = True
        self._alive = False

    def wait(self, timeout=None):
        self.waits.append(timeout)
        if self._timeouts > 0:
            self._timeouts -= 1
            raise subprocess.TimeoutExpired(cmd="audio_tap", timeout=timeout or 0)
        self._alive = False
        return 0


class StartTest(unittest.TestCase):
    def test_start_never_kills_other_taps(self):
        with mock.patch.object(tap, "ensure_binary", return_value=tap.BINARY), \
                mock.patch.object(tap.threading, "Thread"), \
                mock.patch.object(tap.subprocess, "run") as command:
            self.assertTrue(tap.TapCapture(dsp=mock.Mock()).start())
        command.assert_not_called()


class StopTest(unittest.TestCase):
    def _capture(self, proc) -> tap.TapCapture:
        capture = tap.TapCapture(dsp=mock.Mock())
        capture._proc = proc
        return capture

    def test_terminate_then_wait(self):
        proc = _Proc()
        self._capture(proc).stop()
        self.assertTrue(proc.terminated)
        self.assertFalse(proc.killed)
        self.assertEqual(proc.waits, [2])

    def test_force_kill_and_wait_after_timeout(self):
        proc = _Proc(timeout_times=1)
        self._capture(proc).stop()
        self.assertTrue(proc.terminated and proc.killed)
        self.assertEqual(proc.waits, [2, 2])   # terminate 超时后 kill 也要 wait

    def test_stop_releases_dsp_once(self):
        feed = mock.Mock()
        capture = tap.TapCapture(dsp=mock.Mock(), feed=feed)
        capture.stop()
        capture.stop()
        feed.stop.assert_called_once()

    def test_stop_is_idempotent_when_already_dead(self):
        proc = _Proc()
        proc._alive = False
        self._capture(proc).stop()
        self.assertFalse(proc.terminated)


if __name__ == "__main__":
    unittest.main()
