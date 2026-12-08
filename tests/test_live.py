"""Live 协议层测试：本地假服务端，不联网、不产生费用。"""
import asyncio
import base64
import json
import os
import sys
import unittest
from unittest import mock

import numpy as np

try:
    from websockets.asyncio.server import Server, serve
except ImportError as exc:
    raise unittest.SkipTest("Install requirements-live.txt to test Live") from exc

from brain.live import (
    ENTRY,
    IN_RATE,
    OUT_RATE,
    LiveConfig,
    LiveError,
    LiveResampler,
    LiveSession,
    event_audio,
    resample_24k_to_16k,
)

REPLY = np.full(OUT_RATE // 10, 1000, dtype="<i2").tobytes()   # 100 ms 非静音


class FakeServer:
    """最小服务端：created → updated → 用户字幕/两段下行音频 → 关会话。"""

    server: Server

    def __init__(self):
        self.seen: list[dict] = []
        self.headers: dict = {}
        self.url = ""
        self.appends = 0

    async def handler(self, ws):
        self.headers = dict(ws.request.headers)
        await ws.send(json.dumps({
            "type": "session.created", "event_id": "e0",
            "session": {"id": "sess_fake", "model": "default"},
        }))
        async for raw in ws:
            event = json.loads(raw)
            self.seen.append(event)
            kind = event["type"]
            if kind == "session.update":
                await ws.send(json.dumps({
                    "type": "session.updated", "event_id": "e1",
                    "session": {"id": "sess_fake", "model": event["session"]["model"],
                                "modalities": ["text", "audio"],
                                "delegation": {"type": "client"}},
                }))
            elif kind == "session.input_audio.append":
                self.appends += 1
                if self.appends == 2:
                    await ws.send(json.dumps({
                        "type": "session.input_transcript.delta", "event_id": "e2",
                        "delta": "你好", "start_ms": 100, "end_ms": 600,
                    }))
                    for i in range(2):
                        await ws.send(json.dumps({
                            "type": "session.output_audio.delta", "event_id": f"a{i}",
                            "delta": base64.b64encode(REPLY).decode(),
                            "start_ms": i * 100, "end_ms": i * 100 + 100,
                        }))
                    await ws.send(json.dumps({
                        "type": "session.output_transcript.delta", "event_id": "e3",
                        "delta": "你好呀。", "start_ms": 700, "end_ms": 900,
                    }))
                    await ws.send(json.dumps({
                        "type": "session.closed", "event_id": "e4",
                        "reason": "inactivity",
                        "session": {"id": "sess_fake"}, "usage": {"seconds": 3.0},
                    }))
                    return

    async def __aenter__(self):
        self.server = await serve(self.handler, "127.0.0.1", 0)
        port = next(iter(self.server.sockets)).getsockname()[1]
        self.url = f"ws://127.0.0.1:{port}/api-ws/v1/live?model={ENTRY}"
        return self

    async def __aexit__(self, *exc):
        self.server.close()
        await self.server.wait_closed()


async def drive(url: str, *, appends: int = 2) -> tuple[dict, list[dict]]:
    cfg = LiveConfig(api_key="sk-test", url=url, instructions="说中文")
    session = LiveSession(cfg)
    info = await session.open()
    for _ in range(appends):
        await session.send_audio(b"\x00\x00" * 480)
    events = []
    async for event in session.events():
        events.append(event)
    await session.close()
    return info, events


class LiveProtocolTest(unittest.TestCase):
    def test_handshake_and_audio_roundtrip(self):
        async def scenario():
            async with FakeServer() as fake:
                info, events = await drive(fake.url)
                return fake, info, events

        fake, info, events = asyncio.run(asyncio.wait_for(scenario(), 20))
        self.assertEqual(info["session_updated"]["id"], "sess_fake")
        self.assertEqual(fake.headers["authorization"], "Bearer sk-test")
        self.assertIn(f"model={ENTRY}", fake.url)

        update = fake.seen[0]
        self.assertEqual(update["type"], "session.update")
        self.assertEqual(update["session"]["turn_detection"], {"type": "duplex"})
        self.assertEqual(update["session"]["delegation"], {"type": "client"})
        self.assertEqual(update["session"]["modalities"], ["text", "audio"])
        self.assertEqual(update["session"]["instructions"], "说中文")
        self.assertTrue(update["event_id"])

        encoded = [e for e in fake.seen if e["type"] == "session.input_audio.append"]
        self.assertEqual(len(encoded), 2)
        self.assertEqual(base64.b64decode(encoded[1]["audio"]), b"\x00\x00" * 480)

        audio = b"".join(event_audio(e) for e in events)
        self.assertEqual(audio, REPLY * 2)
        kinds = [e["type"] for e in events]
        self.assertEqual(kinds[-1], "session.closed")
        self.assertIn("session.input_transcript.delta", kinds)
        self.assertEqual(
            "".join(e.get("delta", "") for e in events
                    if e["type"] == "session.output_transcript.delta"),
            "你好呀。",
        )

    def test_server_error_raises(self):
        async def scenario():
            async def handler(ws):
                await ws.send(json.dumps({"type": "session.created", "event_id": "e0",
                                          "session": {}}))
                async for raw in ws:
                    await ws.send(json.dumps({
                        "type": "error", "event_id": "e1",
                        "error": {"type": "invalid_request_error",
                                  "code": "invalid_session_configuration",
                                  "message": "bad config"},
                    }))
                    return

            server = await serve(handler, "127.0.0.1", 0)
            port = next(iter(server.sockets)).getsockname()[1]
            try:
                session = LiveSession(LiveConfig(
                    api_key="sk-test", url=f"ws://127.0.0.1:{port}/x?model={ENTRY}"))
                with self.assertRaises(LiveError) as ctx:
                    await session.open()
                await session.close()
                return str(ctx.exception)
            finally:
                server.close()
                await server.wait_closed()

        self.assertIn("invalid_session_configuration", asyncio.run(asyncio.wait_for(scenario(), 20)))


class ResampleTest(unittest.TestCase):
    def test_length_and_amplitude(self):
        pcm = np.full(OUT_RATE, -2000, dtype="<i2").tobytes()  # 1 s
        out = np.frombuffer(resample_24k_to_16k(pcm), dtype="<i2")
        self.assertEqual(out.size, IN_RATE)
        self.assertTrue(np.all(out == -2000))
        self.assertEqual(resample_24k_to_16k(b""), b"")

    def test_arbitrary_split_preserves_samples(self):
        pcm = np.arange(101, dtype="<i2").tobytes()
        stream = LiveResampler()
        self.assertEqual(b"".join(stream.feed(pcm[i:i + 10]) for i in range(0, len(pcm), 10))
                         + stream.finish(), resample_24k_to_16k(pcm))

    def test_rejects_invalid_base64_and_partial_pcm_sample(self):
        for delta in ("%%%%", "YQ=="):
            with self.subTest(delta=delta), self.assertRaises(LiveError):
                event_audio({"type": "session.output_audio.delta", "delta": delta})


class KeyGuardTest(unittest.TestCase):
    def test_missing_key_exits_before_reading_audio(self):
        from scripts import bench_voice
        argv = ["bench_voice.py", "--mode", "live", "--audio", "/nope/missing.wav"]
        with mock.patch.dict(os.environ, {"DASHSCOPE_API_KEY": ""}), \
                mock.patch.object(sys, "argv", argv):
            self.assertEqual(bench_voice.main(), 2)
