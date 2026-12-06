import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from brain.chat import HybridChat
from brain.chat_api import CloudClient, LocalClient
from brain.memory import Memory


class MemoryTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "profile.json"
        self.memory = Memory(self.path)
        self.addAsyncCleanup(self.memory.close)
        self.enterContext(patch("brain.memory.recent_messages", return_value=[]))

    async def test_evict_in_complete_turns_and_retry_failed_batch(self):
        inputs = []

        async def summarize(_, text):
            inputs.append(json.loads(text))
            if len(inputs) == 1:
                raise RuntimeError("unavailable")
            return "新" * 240

        for n in range(30):
            self.memory.record({"role": "user", "content": str(n)},
                               {"role": "assistant", "content": f"reply {n}"}, summarize)
            if n == 23:
                with self.assertLogs("brain.memory", "WARNING"):
                    await asyncio.sleep(0)
                self.assertEqual(self.memory.summary, "")
        await asyncio.sleep(0)
        self.assertEqual([len(batch) for _, batch in inputs], [12, 24])
        self.assertEqual(inputs[1][1][:12], inputs[0][1])
        self.assertEqual(len(self.memory.recent), 36)
        self.assertEqual(self.memory.recent[0]["content"], "12")
        self.assertEqual(self.memory.summary, "新" * 200)
        self.assertEqual(self.memory._evicted, [])

    async def test_profile_written_after_idle_but_prefix_frozen(self):
        with self.path.open("w", encoding="utf-8") as file:
            json.dump({"profile": "启动画像"}, file)
        self.memory.idle_seconds = 0
        cloud = Mock(spec=CloudClient)
        local = Mock(spec=LocalClient, model="local")
        requests = []

        async def reply(req):
            if req[0]["content"].startswith("从旧画像"):
                yield "下一会话画像"
            else:
                requests.append(req)
                yield f"第{len(requests)}个回答。"

        cloud.stream.side_effect = reply
        chat = HybridChat(mode="cloud", local=local, cloud=cloud, memory=self.memory)
        await chat.warmup()
        self.assertEqual([s async for s in chat.stream_sentences("第一问")], ["第1个回答。"])
        await asyncio.sleep(0.01)
        if self.memory._profile_task is not None:
            await self.memory._profile_task
        self.assertEqual(await Memory(self.path).load(), "下一会话画像")
        self.memory.summary = "滚动摘要"
        self.assertEqual([s async for s in chat.stream_sentences("第二问")], ["第2个回答。"])
        self.assertEqual(requests[0][0], requests[1][0])
        self.assertIn("启动画像", requests[1][0]["content"])
        self.assertNotIn("下一会话画像", requests[1][0]["content"])
        self.assertIn("滚动摘要", requests[1][1]["content"])

    async def test_active_turn_resets_idle_and_close_cancels_profile(self):
        called, closed = asyncio.Event(), asyncio.Event()

        async def summarize(_, __):
            called.set()
            try:
                await asyncio.Future()
            finally:
                closed.set()

        self.memory.idle_seconds = 0
        self.memory.record({"role": "user", "content": "问"}, {"role": "assistant", "content": "答"}, summarize)
        self.memory.end(summarize)
        self.memory.begin()
        await asyncio.sleep(0.01)
        self.assertFalse(called.is_set())
        self.memory.end(summarize)
        await asyncio.wait_for(called.wait(), 1)
        await self.memory.close()
        self.assertTrue(closed.is_set())
        self.assertFalse(self.path.exists())

    async def test_local_and_cooldown_never_dispatched_to_either_backend(self):
        for mode in ("local", "auto"):
            with self.subTest(mode=mode):
                local = Mock(spec=LocalClient, model="local")
                cloud = Mock(spec=CloudClient)
                chat = HybridChat(mode=mode, cloud=cloud, local=local, memory=self.memory)
                chat._retry_at = float("inf") if mode == "auto" else 0

                async def reply(_, chat=chat):
                    self.assertIsNone(await chat._summarize("summary", "old messages"))
                    yield "回答。"

                local.stream.side_effect = reply
                self.assertEqual([s async for s in chat.stream_sentences(f"问 {mode}")],
                                 ["回答。"])
                local.stream.assert_called_once()
                cloud.stream.assert_not_called()

    async def test_corrupt_profile_and_failed_save_are_nonfatal(self):
        self.path.write_text("{", encoding="utf-8")
        with self.assertLogs("brain.memory", "WARNING"):
            self.assertEqual(await self.memory.load(), "")
        self.memory.idle_seconds = 0

        async def summarize(_, __):
            return "new"

        self.memory.record({"content": "问"}, {"content": "答"}, summarize)
        with patch("brain.memory._save", side_effect=OSError), self.assertLogs("brain.memory", "WARNING"):
            self.memory.end(summarize)
            await asyncio.sleep(0.01)
            if self.memory._profile_task is not None:
                await self.memory._profile_task
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{")
