"""实验室任务：清单、前置条件、子进程退出码与取消。"""

from __future__ import annotations

import asyncio
import sys
import unittest
from unittest.mock import patch

from app.events import EventBus
from app.labs import LABS, LabRunner


class LabTest(unittest.TestCase):
    def test_catalog_marks_network_and_offline(self) -> None:
        runner = LabRunner(EventBus())
        online = {row["id"]: row for row in runner.catalog(offline=False)}
        offline = {row["id"]: row for row in runner.catalog(offline=True)}
        self.assertTrue(online["vlm_probe"]["needsNetwork"])
        self.assertIn("离线", offline["vlm_probe"]["blocked"])
        self.assertEqual(offline["vad"]["blocked"], "")

    def test_blocked_requires_params(self) -> None:
        runner = LabRunner(EventBus())
        self.assertIn("WAV", runner.blocked("bench_voice", {}, offline=False))
        self.assertEqual(runner.blocked("bench_voice", {"audio": "/tmp/a.wav"}, False), "")
        self.assertEqual(runner.blocked("nope", {}, False), "未知实验")

    def test_run_rejects_blocked_before_spawn(self) -> None:
        runner = LabRunner(EventBus())

        async def attempt() -> None:
            with self.assertRaises(ValueError):
                await runner.run("bench_stt", {}, offline=False)
            with self.assertRaises(ValueError):
                await runner.run("vlm_probe", {}, offline=True)

        asyncio.run(attempt())

    def test_run_streams_and_reports_exit(self) -> None:
        LABS["__probe__"] = {"title": "probe", "desc": "d", "long": False,
                             "argv": lambda p: [sys.executable, "-c", "print('hello'); print('bye')"]}
        runner = LabRunner(EventBus())

        async def flow() -> list[dict]:
            await runner.run("__probe__", {}, offline=False)
            for _ in range(200):
                events = [row for row in runner.bus.since(0)
                          if row["type"] == "lab" and row["data"].get("id") == "__probe__"]
                if any(row["data"].get("event") == "exit" for row in events):
                    return events
                await asyncio.sleep(0.05)
            raise AssertionError("实验没有在 10s 内结束")

        events = asyncio.run(flow())
        lines = [row["data"].get("line") for row in events if row["data"].get("event") == "line"]
        self.assertIn("hello", lines)
        exit_row = [row for row in events if row["data"].get("event") == "exit"][-1]
        self.assertEqual(exit_row["data"]["code"], 0)
        self.assertTrue(exit_row["data"]["ok"])
        LABS.pop("__probe__", None)

    def test_start_in_progress_blocks_duplicate_and_is_reaped_on_shutdown(self) -> None:
        runner = LabRunner(EventBus())
        key = "__probe__"
        spec = {"title": "probe", "desc": "d", "long": False,
                "argv": lambda p: [sys.executable, "-c", "import time; time.sleep(2)"]}

        async def flow() -> None:
            entered, release = asyncio.Event(), asyncio.Event()
            spawn = asyncio.create_subprocess_exec
            processes = []

            async def delayed(*args, **kwargs):
                entered.set()
                await release.wait()
                proc = await spawn(*args, **kwargs)
                processes.append(proc)
                return proc

            with patch.dict(LABS, {key: spec}), patch("asyncio.create_subprocess_exec", delayed):
                first = asyncio.create_task(runner.run(key, {}, False))
                try:
                    await asyncio.wait_for(entered.wait(), 1)
                    self.assertTrue(runner.catalog(False)[-1]["running"])
                    with self.assertRaisesRegex(ValueError, "已在运行"):
                        await asyncio.wait_for(runner.run(key, {}, False), 1)
                    shutdown = asyncio.create_task(runner.stop_all())
                    await asyncio.sleep(0)
                    self.assertFalse(shutdown.done())
                    release.set()
                    await asyncio.wait_for(shutdown, 3)
                    self.assertIsNotNone(processes[0].returncode)
                finally:
                    release.set()
                    await first
                    await runner.stop_all()

        asyncio.run(flow())

    def test_cancel_unknown_is_false(self) -> None:
        runner = LabRunner(EventBus())

        async def attempt() -> bool:
            return await runner.cancel("missing")

        self.assertFalse(asyncio.run(attempt()))


if __name__ == "__main__":
    unittest.main()
