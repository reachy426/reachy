"""TTS worker 循环：Ctrl-C / shutdown 都干净退出，不抛异常栈。"""
import queue
import unittest

from brain.tts_worker import _serve


class _Inbox(queue.Queue):
    def __init__(self, items, interrupt_after=False):
        super().__init__()
        self.items = list(items)
        self.interrupt_after = interrupt_after

    def get(self, *args, **kwargs):
        if not self.items:
            if self.interrupt_after:
                raise KeyboardInterrupt
            raise AssertionError("不应再取请求")
        return self.items.pop(0)


class ServeTest(unittest.TestCase):
    def test_keyboard_interrupt_returns_cleanly(self):
        seen = []

        def handle(kind, req):
            seen.append((kind, req))
            return True

        self.assertIsNone(_serve(_Inbox([("synth", {"n": 1})], interrupt_after=True), handle))
        self.assertEqual(seen, [("synth", {"n": 1})])

    def test_shutdown_stops_loop(self):
        seen = []

        def handle(kind, req):
            seen.append(kind)
            return kind != "shutdown"

        _serve(_Inbox([("idle", {}), ("shutdown", {}), ("synth", {})]), handle)
        self.assertEqual(seen, ["idle", "shutdown"])


if __name__ == "__main__":
    unittest.main()
