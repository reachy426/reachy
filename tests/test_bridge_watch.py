"""Bridge 孤儿回收：父进程消失后必须自行退出，避免遗留几 GB 的 TTS/STT 进程。"""
import threading
import unittest
from unittest import mock

from app import bridge


class _Server:
    def __init__(self) -> None:
        self.should_exit = False


class ParentWatchTest(unittest.TestCase):
    def _watch(self, pids: list[int]) -> _Server:
        """按 pids 依次返回父进程 pid；线程跑完/被 SystemExit 打断后返回 server。"""
        server, queue = _Server(), iter(pids)
        calls = {"sleeps": 0}

        def fake_sleep(_seconds: float) -> None:
            calls["sleeps"] += 1
            if calls["sleeps"] > 30:      # 存活用例的止损：不让死循环拖住测试
                raise SystemExit

        with mock.patch("app.bridge.os.getppid", side_effect=lambda: next(queue, pids[-1])), \
                mock.patch("app.bridge.time.sleep", side_effect=fake_sleep):
            bridge._watch_parent(server)
            for thread in threading.enumerate():
                if thread.name == "bridge-parent-watch":
                    thread.join(timeout=2)
        return server

    def test_exits_once_parent_pid_changes(self):
        self.assertTrue(self._watch([4242, 1]).should_exit)

    def test_keeps_running_while_parent_alive(self):
        self.assertFalse(self._watch([4242]).should_exit)


if __name__ == "__main__":
    unittest.main()
