import asyncio
import os
import subprocess
import sys
import threading
import time
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient

from app import fake
from app.bridge import TOKEN, create_app
from app.daemon_supervisor import DaemonSupervisor
from app.interaction_owner import InteractionBusy, interaction_owner
from app.session import RobotSession
from brain import chat_api, vision_tool


def test_switch_keeps_audio_and_models_and_only_reloads_chat():
    async def run():
        capture = Mock()
        source = Mock(return_value=(capture, "mic"))
        make_tts = Mock(side_effect=fake.FakeTTS)
        make_stt = Mock(side_effect=fake.FakeSTT)
        make_chat = Mock(side_effect=fake.FakeLLM)
        session = RobotSession(fake.FakeMini(), factories=fake.factories() | {
            "source": source, "tts": make_tts, "stt": make_stt, "chat": make_chat,
        })
        try:
            await session.start("voice", "none")
            duplex, tts, chat = session.duplex, session.tts, session.llm
            await session.start("walle", "none")
            assert not session.snapshot()["ttsReady"]
            assert not await session.say("hi")
            await session.start("voice", "none")
            tasks = session._tasks
            await session.start("voice", "none")
            assert session._tasks is tasks
            assert session.duplex is duplex and session.tts is tts and session.llm is chat
            await session.start("voice", "none", reload=("llm",))
            assert session.duplex is duplex and session.tts is tts and session.llm is not chat
            source.assert_called_once()
            make_tts.assert_called_once()
            make_stt.assert_called_once()
            assert make_chat.call_count == 2
            capture.stop.assert_not_called()
        finally:
            await session.stop()
        capture.stop.assert_called_once()

    asyncio.run(run())


def test_cancelled_tts_load_closes_late_worker():
    async def run():
        released = threading.Event()
        started = asyncio.Event()
        finished = asyncio.Event()
        worker = Mock(close=AsyncMock(side_effect=finished.set))
        loop = asyncio.get_running_loop()

        def load():
            loop.call_soon_threadsafe(started.set)
            assert released.wait(2)
            return worker

        task = asyncio.create_task(RobotSession._load_tts(load))
        try:
            await asyncio.wait_for(started.wait(), 1)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            released.set()
        await asyncio.wait_for(finished.wait(), 1)
        worker.close.assert_awaited_once()

    asyncio.run(run())


def test_music_starts_from_idle_and_stops():
    app = create_app(fake=True)
    with TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"}) as client:
        assert client.post("/api/session/connect").status_code == 200
        assert client.post("/api/actions/music", json={"enabled": True}).json()["enabled"]
        state = client.get("/api/state").json()["session"]
        assert state["mode"] == "music"
        assert state["active"] or client.get("/api/state").json()["sessionStarting"]
        assert not client.post("/api/actions/music", json={"enabled": False}).json()["enabled"]
        assert not client.get("/api/state").json()["session"]["active"]


def test_offline_overrides_cloud_and_rejects_remote_local_url(monkeypatch):
    monkeypatch.setenv("REACHY_OFFLINE", "1")
    monkeypatch.setenv("LLM_MODE", "cloud")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fake")
    monkeypatch.setenv("LOCAL_LLM_BASE_URL", "http://127.0.0.1:8080/v1")
    cloud, local = Mock(), Mock()
    monkeypatch.setattr(chat_api, "CloudClient", cloud)
    monkeypatch.setattr(chat_api, "LocalClient", local)
    assert chat_api.make_chat().mode == "local"
    cloud.assert_not_called()
    assert not vision_tool.available()
    monkeypatch.setenv("LOCAL_LLM_BASE_URL", "https://example.com/v1")
    with pytest.raises(ValueError, match="回环地址"):
        chat_api.make_chat()


def test_daemon_owned_only_and_existing_one_reused(monkeypatch):
    daemon = DaemonSupervisor("127.0.0.1", 8000)
    spawn = Mock()
    monkeypatch.setattr(daemon, "status", lambda: {"ready": True})
    monkeypatch.setattr("app.daemon_supervisor.subprocess.Popen", spawn)
    assert asyncio.run(daemon.ensure()) == {"ready": True}
    daemon.shutdown()
    spawn.assert_not_called()
    daemon._spawn()
    args = spawn.call_args.args[0]
    assert args[0] == sys.executable and "--no-media" in args
    spawn.return_value.poll.return_value = None
    daemon.shutdown()
    spawn.return_value.terminate.assert_called_once()
    spawn.return_value.wait.assert_called_once_with(timeout=5)


def test_real_owner_lock_rejects_duplicate_and_releases(tmp_path):
    path = tmp_path / "lock"
    with interaction_owner(path), pytest.raises(InteractionBusy), interaction_owner(path):
        pytest.fail("opened a second real interaction")
    with interaction_owner(path):
        assert path.exists()


def test_app_owned_fake_bridge_exits_when_parent_pipe_closes(tmp_path):
    handshake = tmp_path / "handshake.json"
    with subprocess.Popen(
        [sys.executable, "-m", "app.bridge", "--fake-mini", "--no-connect", "--watch-stdin",
         "--handshake", str(handshake)],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env=os.environ.copy(),
    ) as proc:
        try:
            deadline = time.monotonic() + 6
            while not handshake.exists() and proc.poll() is None and time.monotonic() < deadline:
                time.sleep(0.03)
            assert handshake.exists() and proc.poll() is None
            assert proc.stdin is not None
            proc.stdin.close()
            assert proc.wait(timeout=5) == 0
        finally:
            if proc.poll() is None:
                proc.kill()
