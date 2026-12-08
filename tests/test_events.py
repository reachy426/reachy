"""事件总线、stdout tee 与日志补洞。"""

from __future__ import annotations

import asyncio
import io
import unittest

from app.events import EventBus, StdoutTee, TeeQueue, redact


class EventBusTest(unittest.TestCase):
    def test_seq_monotonic_and_since(self) -> None:
        bus = EventBus(history=4)
        for i in range(6):
            bus.emit("log", line=str(i))
        self.assertEqual(bus.last_seq, 6)
        rows = bus.since(2)
        self.assertEqual([row["seq"] for row in rows], [3, 4, 5, 6])
        self.assertEqual(len(bus.since(0)), 4)  # 环形上限

    def test_payload_keeps_reserved_words(self) -> None:
        bus = EventBus()
        event = bus.emit("move", kind="emotion", name="yes1", type="x")
        self.assertEqual(event["type"], "move")
        self.assertEqual(event["data"]["kind"], "emotion")

    def test_subscribe_receives_in_loop(self) -> None:
        bus = EventBus()

        async def run() -> list[dict]:
            bus.bind_loop(asyncio.get_running_loop())
            queue = bus.subscribe()
            bus.emit("log", line="hello")
            got = [await asyncio.wait_for(queue.get(), timeout=1.0)]
            bus.unsubscribe(queue)
            return got

        rows = asyncio.run(run())
        self.assertEqual(rows[0]["data"]["line"], "hello")

    def test_redaction(self) -> None:
        self.assertNotIn("sk-abc", redact("Authorization: Bearer sk-abc123"))


class TeeTest(unittest.TestCase):
    def test_stdout_becomes_log_and_transcript(self) -> None:
        bus = EventBus()
        buffer = io.StringIO()
        tee = StdoutTee(bus, buffer)
        tee.write("[STT] 转写：你好\n[REPLY] 我在\n[GROOVE] 曲风=funk 曲目=x\n")
        lines = [row for row in bus.since(0) if row["type"] == "log"]
        self.assertEqual(len(lines), 3)
        self.assertTrue(buffer.getvalue().startswith("[STT]"))
        kinds = [row["type"] for row in bus.since(0)]
        self.assertIn("transcript", kinds)
        self.assertIn("music", kinds)

    def test_tap_health_becomes_separate_music_event(self) -> None:
        bus = EventBus()
        tee = StdoutTee(bus, io.StringIO())
        tee.write("[TAP] state=requesting\n[TAP] state=silent\n[TAP] state=streaming\n")
        events = [row["data"] for row in bus.since(0) if row["type"] == "music"]
        self.assertEqual(events, [{"event": "tap", "status": s} for s in ("requesting", "silent", "streaming")])

    def test_isatty_and_partial_lines(self) -> None:
        bus = EventBus()
        tee = StdoutTee(bus, io.StringIO())
        self.assertFalse(tee.isatty())
        tee.write("半行")
        self.assertFalse([row for row in bus.since(0) if row["type"] == "log"])
        tee.write("结束\n")
        self.assertTrue([row for row in bus.since(0) if row["type"] == "log"])

    def test_tee_queue_emits_user_transcript(self) -> None:
        bus = EventBus()

        async def run() -> None:
            queue = TeeQueue(bus)
            await queue.get() if False else None
            queue.put_nowait((3, "你好"))
            self.assertEqual(await queue.get(), (3, "你好"))

        asyncio.run(run())
        self.assertEqual(bus.since(0)[0]["data"]["text"], "你好")


if __name__ == "__main__":
    unittest.main()
