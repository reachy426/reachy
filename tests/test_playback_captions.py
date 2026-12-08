"""Captions follow the PCM consumer, not synthesis, and stale callbacks cannot speak."""

import asyncio
import queue
import threading
from unittest import IsolatedAsyncioTestCase, TestCase

import numpy as np
from fastapi.testclient import TestClient

from app.bridge import TOKEN, create_app
from brain.speak import stream_speak
from robot.audio import DuplexAudio


class Reply:
    async def stream_sentences(self, _text):
        yield "你好，很高兴见到你。"


class Voice:
    async def stream(self, _text):
        yield np.ones(5, dtype=np.float32)
        yield np.ones(5, dtype=np.float32)


class PlaybackCaptionsTest(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.events = []
        self.interrupt = asyncio.Event()
        self.audio = DuplexAudio.__new__(DuplexAudio)
        self.audio._spk = queue.Queue()
        self.audio._lock = threading.Lock()
        self.audio._partial = np.empty(0, dtype=np.float32)
        self.audio.fx = None
        await stream_speak(1, "hello", Reply(), Voice(), self.audio, asyncio.Event(),
                           lambda: True, lambda: None, lambda _value: None,
                           on_playback=lambda phase, **data: self.events.append((phase, data)),
                           interrupt=self.interrupt)

    def consume(self, n):
        callbacks = []
        samples = self.audio._read_spk(n, callbacks)
        for callback in callbacks:
            callback()
        return samples

    async def test_only_visible_while_the_buffer_is_playing(self):
        self.assertEqual(self.events, [])
        self.assertEqual(self.consume(4).tolist(), [1] * 4)
        self.assertEqual(self.events[0][0], "caption")
        self.assertEqual(self.events[0][1]["text"], "你好，很高兴见到你。")
        self.assertEqual(self.consume(7).tolist(), [1] * 6 + [0])
        self.assertEqual([phase for phase, _ in self.events], ["caption", "output", "ready"])

    async def test_interrupt_invalidates_callbacks_already_removed_from_queue(self):
        callbacks = []
        self.audio._read_spk(4, callbacks)
        self.interrupt.set()
        self.audio.clear_spk()
        for callback in callbacks:
            callback()
        self.assertEqual(self.events, [])
        self.assertFalse(self.consume(6).any())


class LiveCaptionProtocolTest(TestCase):
    def test_websocket_distinguishes_history_from_live(self):
        app = create_app(fake=True, auto_connect=False)
        with TestClient(app) as client:
            app.state.bus.emit("dialogue", phase="caption", text="old")
            with client.websocket_connect(f"/api/events?token={TOKEN}") as socket:
                self.assertTrue(socket.receive_json()["replay"])
                app.state.bus.emit("dialogue", phase="caption", text="now")
                event = socket.receive_json()
                self.assertFalse(event.get("replay", False))
                self.assertEqual(event["data"]["text"], "now")
