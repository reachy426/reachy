"""Production bridge path with fake microphones/models, not --fake-mini."""

import asyncio
from unittest.mock import AsyncMock, Mock

import httpx
import numpy as np
import pytest

from app import fake
from app.bridge import TOKEN, create_app
from app.daemon_supervisor import DaemonError
from app.session import RobotSession
from config import config
from robot.audio import FRAME_SAMPLES


class Audio(fake.FakeDuplex):
    def __init__(self, *, gain):
        super().__init__(gain)
        self.frames = asyncio.Queue()

    async def read(self, timeout=None):
        return await self.frames.get()

    def utterance(self):
        for level in [0.15] * 10 + [0.0] * config.vad_silence_frames:
            self.frames.put_nowait(np.full(FRAME_SAMPLES, level, dtype=np.float32))


class VAD(fake.FakeVAD):
    def is_speech(self, frame):
        return frame[0] > 0


class Chat(fake.FakeLLM):
    async def stream_sentences(self, text):
        self.turns.append(text)
        yield "蓝鲸是世界上最大的动物。"


def bridge(monkeypatch, **factories):
    app = create_app(auto_connect=False, mac_audio=True)
    devices = Mock(return_value=(2, 3))
    open_duplex = Mock(side_effect=lambda pair, *, gain: Audio(gain=gain))
    fake_factories = fake.factories() | {"vad": VAD, "chat": Chat} | factories
    monkeypatch.setattr("app.state.system_devices", devices)
    monkeypatch.setattr("app.state.DuplexAudio", open_duplex)
    monkeypatch.setattr("app.state.RobotSession", lambda mini, bus, factories:
                        RobotSession(mini, bus, factories=fake_factories | factories))
    monkeypatch.setattr("brain.turn.append_turn", Mock())
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test",
                               headers={"Authorization": f"Bearer {TOKEN}"})
    return app.state.runtime, client, devices, open_duplex


async def wait_until(condition):
    async with asyncio.timeout(3):
        while not condition():
            await asyncio.sleep(0.01)


def test_turn_and_music_while_daemon_is_pending_then_fails(monkeypatch):
    async def run():
        daemon_started, daemon_release, chat_release = (asyncio.Event() for _ in range(3))
        stt = Mock(transcribe=AsyncMock(return_value="世界上最大的动物是什么？"),
                   warmup=AsyncMock(), last_emotion=None)

        class WaitingChat(Chat):
            async def warmup(self):
                await chat_release.wait()

        chat = WaitingChat()
        runtime, client, devices, open_duplex = bridge(monkeypatch, stt=lambda: stt, chat=lambda: chat)
        monkeypatch.setattr(runtime.daemon, "status", lambda: None)

        async def ensure():
            daemon_started.set()
            await daemon_release.wait()
            raise DaemonError("no robot")

        monkeypatch.setattr(runtime.daemon, "ensure", ensure)
        async with client:
            connection = asyncio.create_task(client.post("/api/session/connect"))
            try:
                await daemon_started.wait()
                assert (await client.post("/api/session/audio", json={"available": True})).is_success
                session = runtime.session
                await wait_until(lambda: session.fsm is not None)
                assert runtime.snapshot()["sessionStarting"] and not session.active
                assert (await client.post("/api/actions/music", json={"enabled": True})).json()["enabled"]
                assert session.snapshot()["music"]
                await client.post("/api/actions/music", json={"enabled": False})
                chat_release.set()
                await wait_until(lambda: session.active)
                assert not connection.done() and session.mini is None
                session.duplex.utterance()
                await wait_until(lambda: session.duplex.played > 0)
                assert chat.turns == ["世界上最大的动物是什么？"]
                assert any(event["type"] == "transcript" and event["data"]["role"] == "user"
                           for event in runtime.bus.since(0))
                stt.warmup.assert_awaited_once()
                open_duplex.assert_called_once_with((2, 3), gain=2.0)
                daemon_release.set()
                assert (await connection).json()["hardwareError"] == "no robot"
                assert session.active and not runtime.snapshot()["daemon"]["reachable"]
                assert (await client.post("/api/actions/pose", json={})).status_code == 409
            finally:
                daemon_release.set()
                await connection
                await runtime.shutdown()
        devices.assert_called_once()

    asyncio.run(run())


def test_missing_devices_wait_music_works_and_hotplug_resumes(monkeypatch):
    async def run():
        runtime, client, devices, _ = bridge(monkeypatch)
        async with client:
            try:
                assert (await client.post("/api/session/audio", json={"available": False})).is_success
                assert not runtime.session.active and not runtime.snapshot()["sessionStarting"]
                assert (await client.post("/api/actions/music", json={"enabled": True})).json()["enabled"]
                await wait_until(lambda: runtime.session.active)
                assert runtime.session.mode == "music" and runtime.session.duplex is None
                for _ in range(3):
                    await client.get("/api/state")
                devices.assert_not_called()
                await client.post("/api/session/audio", json={"available": True})
                await wait_until(lambda: runtime.session.active and runtime.session.mode == "voice")
                assert runtime.session.snapshot()["music"]
                assert runtime.session.set_fx("clean")
                models = runtime.session.stt, runtime.session.tts, runtime.session.llm
                await client.post("/api/session/audio", json={"available": False})
                await wait_until(lambda: runtime.session.active and runtime.session.mode == "music")
                devices.assert_called_once()
                await client.post("/api/session/audio", json={"available": True})
                await wait_until(lambda: runtime.session.active and runtime.session.mode == "voice")
                assert models == (runtime.session.stt, runtime.session.tts, runtime.session.llm)
                assert runtime.session.snapshot()["fx"] == "clean"
                assert devices.call_count == 2
                await client.post("/api/session/stop")
                await client.post("/api/session/audio", json={"available": True})
                assert not runtime.snapshot()["sessionStarting"] and not runtime.session.active
                assert devices.call_count == 2
            finally:
                await runtime.shutdown()

    asyncio.run(run())


def test_music_keeps_working_if_voice_warmup_fails(monkeypatch):
    async def run():
        release = asyncio.Event()

        class FailedChat(Chat):
            async def warmup(self):
                await release.wait()
                raise RuntimeError("model unavailable")

        runtime, client, _, _ = bridge(monkeypatch, chat=FailedChat)
        async with client:
            try:
                await client.post("/api/session/audio", json={"available": True})
                await client.post("/api/actions/music", json={"enabled": True})
                release.set()
                await wait_until(lambda: runtime.session.active and runtime.session.mode == "music")
                assert runtime.session.snapshot()["music"]
                assert runtime.error == "RuntimeError: model unavailable"
            finally:
                await runtime.shutdown()

    asyncio.run(run())


@pytest.mark.parametrize("failure", [RuntimeError("SDK disconnected"), OSError("device removed")])
def test_motion_failure_leaves_mac_voice_running(monkeypatch, failure):
    async def run():
        runtime, client, devices, _ = bridge(monkeypatch)
        mini = Mock()
        mini.client.is_connected.return_value = True
        mini.set_target.side_effect = failure
        monkeypatch.setattr(runtime.daemon, "status", lambda: {"serial": "test"})
        monkeypatch.setattr(runtime, "_connect_sdk", lambda: mini)
        async with client:
            try:
                await client.post("/api/session/audio", json={"available": True})
                await wait_until(lambda: runtime.session.active)
                await client.post("/api/session/connect")
                await wait_until(lambda: runtime.stage == "hardware_error")
                assert runtime.session.active and runtime.session.fsm.mini is None
                assert not runtime.snapshot()["daemon"]["reachable"]
                devices.assert_called_once()
            finally:
                await runtime.shutdown()
        mini.client.disconnect.assert_called_once()

    asyncio.run(run())
