"""Safety regressions with synthetic devices, provider sockets and subprocesses."""

import asyncio
import threading
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from app import fake
from app.events import EventBus
from app.labs import LabRunner
from app.session import RobotSession
from app.state import BridgeRuntime


def test_music_off_cancels_queued_standalone_before_audio_opens(monkeypatch):
    async def run():
        monkeypatch.setenv("REACHY_VOICE_BACKEND", "local")
        runtime = BridgeRuntime(EventBus(), fake=True)
        audio = Mock(side_effect=fake.FakeDuplex)
        session = runtime.get_session()
        session._factory["duplex"] = audio
        try:
            assert (await runtime.set_music(True, None))["enabled"]
            assert not (await runtime.set_music(False, None))["enabled"]
            assert not session.active
            audio.assert_not_called()
        finally:
            await runtime.shutdown()

    asyncio.run(asyncio.wait_for(run(), 3))


@pytest.mark.parametrize("step", ["enable_motors", "goto_target"])
def test_failed_soft_start_releases_sdk_client_and_media(monkeypatch, step):
    from robot import connection

    mini = Mock()
    getattr(mini, step).side_effect = RuntimeError("USB lost during startup")
    monkeypatch.setattr(connection, "ReachyMini", Mock(return_value=mini))
    sdk = connection.ReachyConnection()
    with pytest.raises(RuntimeError, match="USB lost"):
        sdk.connect()
    assert sdk.mini is None
    mini.media_manager.close.assert_called_once()
    mini.client.disconnect.assert_called_once()


def test_demo_moves_and_metadata_do_not_contact_real_services(monkeypatch):
    from music import loop

    async def run():
        monkeypatch.setenv("REACHY_VOICE_BACKEND", "local")
        no_media = Mock(side_effect=AssertionError("demo accessed real media"))
        monkeypatch.setattr(loop, "config", replace(loop.config, music_meta_source="auto", spotify_client_id="demo"))
        monkeypatch.setattr(loop, "build_source", no_media)
        monkeypatch.setattr(loop, "SpotifyWebApi", no_media)
        monkeypatch.setattr("motion.player.MovePlayer._load", no_media)
        session = RobotSession(fake.FakeMini(), factories=fake.factories())
        try:
            await session.start("walle", "none")
            assert await session.play("emotion", "yes1")
            while session.fsm.moves._want is not None:
                await asyncio.sleep(0.01)
            no_media.assert_not_called()
        finally:
            await session.stop()

    asyncio.run(asyncio.wait_for(run(), 3))


@pytest.mark.parametrize("phase", ["prepare", "capture"])
def test_tap_startup_cancellation_closes_late_resources(monkeypatch, phase):
    from music import tap

    async def run():
        monkeypatch.setenv("REACHY_VOICE_BACKEND", "local")
        entered, release = threading.Event(), threading.Event()
        capture = Mock()

        def gate():
            entered.set()
            assert release.wait(2)

        def prepare(source):
            if phase == "prepare":
                gate()
            return Path("unused-audio-tap")

        def start(*args, **kwargs):
            if phase == "capture":
                gate()
            return capture, "mic"

        start_source = Mock(side_effect=start)
        monkeypatch.setattr(tap, "prepare_source", prepare)
        monkeypatch.setattr(tap, "start_prepared_source", start_source)
        factories = fake.factories()
        factories.pop("source")
        audio = fake.FakeDuplex()
        session = RobotSession(None, factories=factories)
        starting = asyncio.create_task(session.start("walle", "none", duplex=audio))
        try:
            assert await asyncio.to_thread(entered.wait, 1)
            starting.cancel()
            if phase == "capture":
                await asyncio.sleep(0)
                assert not starting.done()
                release.set()
            with pytest.raises(asyncio.CancelledError):
                await starting
            assert audio._stop.is_set()
            if phase == "prepare":
                start_source.assert_not_called()
            else:
                capture.stop.assert_called_once()
        finally:
            release.set()
            await asyncio.gather(starting, return_exceptions=True)
            await session.stop()

    asyncio.run(asyncio.wait_for(run(), 3))


def test_offline_rejects_cloud_bench_and_waits_for_inflight_live_lab(monkeypatch):
    async def run():
        monkeypatch.setenv("REACHY_OFFLINE", "0")
        bus = EventBus()
        labs = LabRunner(bus)
        runtime = BridgeRuntime(bus, labs=labs)
        entered, release, exited = (asyncio.Event() for _ in range(3))
        proc = Mock(pid=1234, returncode=None)

        async def wait():
            await exited.wait()
            return proc.returncode

        async def readline():
            await exited.wait()
            return b""

        def terminate():
            proc.returncode = -15
            exited.set()

        async def spawn(*args, **kwargs):
            entered.set()
            await release.wait()
            return proc

        proc.wait = wait
        proc.stdout.readline = readline
        proc.terminate = terminate
        spawn = Mock(side_effect=spawn)
        monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
        live = {"audio": "synthetic.wav", "mode": "live"}
        first = asyncio.create_task(labs.run("bench_voice", live, runtime.offline))
        try:
            await entered.wait()
            switching = asyncio.create_task(runtime.set_offline(True))
            while not runtime.offline:
                await asyncio.sleep(0)
            assert not switching.done()
            with pytest.raises(ValueError, match="离线"):
                await labs.run("bench_voice", {**live, "mode": "local", "llmMode": "cloud"}, runtime.offline)
            release.set()
            assert (await switching)["offline"]
            assert proc.returncode == -15
            spawn.assert_called_once()
        finally:
            release.set()
            await first
            await runtime.shutdown()

    asyncio.run(asyncio.wait_for(run(), 3))


@pytest.mark.parametrize("offline", [True, False])
def test_live_rechecks_offline_at_the_socket_open_boundary(monkeypatch, offline):
    pytest.importorskip("websockets.asyncio.client")
    from app.session_live import LiveDialogue
    from brain.live import LiveConfig, LiveError
    from brain.runtime import ReachyFSM

    async def run():
        async def events():
            await asyncio.Future()
            yield {}
        monkeypatch.setenv("REACHY_OFFLINE", "1" if offline else "0")
        ready = asyncio.get_running_loop().create_future()
        live = Mock(config=LiveConfig("dummy"), open=AsyncMock(), close=AsyncMock(), events=events)
        session = RobotSession(None, factories=fake.factories())
        dialogue = LiveDialogue(session, ReachyFSM(None), fake.FakeDuplex(), live)
        running = asyncio.create_task(dialogue.run(ready.get_loop().time() + 0.05, ready))
        with pytest.raises(LiveError, match="离线" if offline else "连接时间上限"):
            await (ready if offline else running)
        assert live.open.await_count == int(not offline)
        live.close.assert_awaited_once()
    asyncio.run(asyncio.wait_for(run(), 2))
