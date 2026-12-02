"""Replay timing and Live receive-loop regression coverage; no cloud or devices."""
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from scripts.bench_voice import elapsed
from scripts.voice_replay import Speaker


class ReplayTest(unittest.IsolatedAsyncioTestCase):
    async def test_first_non_silent_block_uses_same_tail_even_for_early_reply(self):
        marks = {"user_tail": asyncio.get_running_loop().time() + 1}
        speaker = Speaker(marks)
        await speaker.write_pcm(bytes(960))
        await speaker.write_pcm(b"\x80\x02")
        await speaker.finish()
        await speaker.consume()
        self.assertLess(elapsed(marks, "first_sound", "user_tail"), 0)
        self.assertEqual(speaker.reply, bytes(960) + b"\x80\x02")

    async def test_live_receives_audio_after_initial_network_pause(self):
        try:
            from scripts import voice_live
        except ImportError as exc:
            self.skipTest(str(exc))

        class Session:
            config = SimpleNamespace(voice="test")
            closed = False

            async def open(self):
                return {"session_updated": {"model": "test"}}

            async def send_audio(self, pcm):
                self.sent = pcm

            async def events(self):
                await asyncio.sleep(0.6)
                yield {"type": "session.input_transcript.delta", "delta": "你好"}
                yield {"type": "session.output_transcript.delta", "delta": "你好呀"}
                yield {"type": "session.output_audio.delta", "delta": "AgACAAIA"}
                await asyncio.Future()

            async def close(self, graceful):
                self.closed = graceful
                return {"usage": {"seconds": 3}}

        async def fake_replay(pcm, send, marks, tail_sample):
            await send(pcm)

        marks = {}
        speaker = Speaker(marks)
        session = Session()
        with patch.object(voice_live, "LiveSession", return_value=session), \
                patch.object(voice_live, "replay", fake_replay):
            async with asyncio.timeout(4):
                async with asyncio.TaskGroup() as tasks:
                    tasks.create_task(speaker.consume())
                    report = await voice_live.run_live(b"\0\0", 1, marks, speaker, "test", "", "")
        self.assertTrue(session.closed)
        self.assertEqual(session.sent, b"\0\0")
        self.assertEqual(report, {"input_transcript": "你好", "output_transcript": "你好呀"})
        self.assertEqual(speaker.reply, b"\x02\0" * 2)
        self.assertEqual(marks["billed_seconds"], 3)
