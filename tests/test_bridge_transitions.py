"""Bridge lifecycle regressions using synthetic SDK and threaded motion."""

import asyncio
import threading
from unittest.mock import Mock

import httpx
import pytest

from app.bridge import TOKEN, create_app
from app.daemon_supervisor import DaemonError
from app.fake import FakeMini
from app.events import EventBus
from app.session_launch import SessionStartError
from app.state import BridgeRuntime


def client_for(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://bridge",
                             headers={"Authorization": f"Bearer {TOKEN}"})


@pytest.mark.parametrize(("motion", "cancel"), [
    ("/api/panic", False), ("/api/actions/pose", False), ("/api/actions/pose", True),
])
def test_motion_in_progress_rejects_start_and_pose(monkeypatch, motion, cancel):
    async def run():
        app = create_app(fake=True, auto_connect=False)
        entered, release = threading.Event(), threading.Event()

        def hold_motion(*args, **kwargs):
            entered.set()
            release.wait(3)

        async with client_for(app) as client:
            await client.post("/api/session/connect")
            with monkeypatch.context() as m:
                m.setattr(FakeMini, "goto_target", hold_motion)
                moving = asyncio.create_task(client.post(motion, json={}))
                try:
                    assert await asyncio.to_thread(entered.wait, 2)
                    if cancel:
                        for _ in range(2):
                            moving.cancel()
                            await asyncio.sleep(0)
                    async with asyncio.timeout(1):
                        start = await client.post("/api/session/start", json={"fx": "none"})
                        pose = await client.post("/api/actions/pose", json={"pitch": 3})
                    assert start.status_code == pose.status_code == 409
                finally:
                    release.set()
                    if cancel:
                        with pytest.raises(asyncio.CancelledError):
                            await moving
                    else:
                        assert (await moving).is_success
            assert not (await client.get("/api/state")).json()["session"]["active"]
            assert (await client.post("/api/session/start", json={"fx": "none"})).is_success
            await client.post("/api/shutdown")

    asyncio.run(run())


@pytest.mark.parametrize("failure", ["daemon", "sdk"])
def test_reconnect_checks_existing_connection(monkeypatch, failure):
    async def run():
        app = create_app(auto_connect=False)
        runtime = app.state.runtime
        class SDKDouble(FakeMini):
            def __init__(self, client):
                super().__init__()
                self.client = client

        sdk_clients = [Mock(is_connected=Mock(return_value=True)) for _ in range(2)]
        minis = [SDKDouble(client) for client in sdk_clients]
        connect_sdk = Mock(side_effect=minis)
        status = Mock(return_value={"serial": "synthetic"})

        async def unavailable():
            raise DaemonError("synthetic daemon unavailable")

        monkeypatch.setattr(runtime, "_connect_sdk", connect_sdk)
        monkeypatch.setattr(runtime.daemon, "status", status)
        monkeypatch.setattr(runtime.daemon, "ensure", unavailable)
        async with client_for(app) as client:
            assert (await client.post("/api/session/connect")).json()["stage"] == "connected"
            assert (await client.post("/api/session/connect")).json()["stage"] == "connected"
            assert connect_sdk.call_count == 1
            if failure == "daemon":
                status.return_value = None
                lost = (await client.post("/api/session/connect")).json()
                assert lost["stage"] == "hardware_error"
                assert lost["hardwareError"] == "synthetic daemon unavailable"
                assert not lost["daemon"]["reachable"] and not lost["session"]["active"]
                status.return_value = {"serial": "synthetic"}
            else:
                sdk_clients[0].is_connected.return_value = False
            recovered = (await client.post("/api/session/connect")).json()
            assert recovered["stage"] == "connected" and recovered["daemon"]["reachable"]
            assert connect_sdk.call_count == 2
            sdk_clients[0].disconnect.assert_called_once()
            await client.post("/api/shutdown")
            state = (await client.get("/api/state")).json()
            assert state["stage"] == "closed" and not state["daemon"]["reachable"]
            sdk_clients[1].disconnect.assert_called_once()

    asyncio.run(run())


def test_close_latches_before_transition_and_discards_queued_connect(monkeypatch):
    async def run():
        runtime = BridgeRuntime(EventBus())
        probe_entered, probe_release = threading.Event(), threading.Event()

        def status():
            probe_entered.set()
            assert probe_release.wait(2)
            return {"serial": "synthetic"}

        monkeypatch.setattr(runtime.daemon, "status", status)
        connect_sdk = Mock(side_effect=AssertionError("SDK must not open after close"))
        monkeypatch.setattr(runtime, "_connect_sdk", connect_sdk)
        first = asyncio.create_task(runtime.connect())
        closing = queued = None
        try:
            assert await asyncio.to_thread(probe_entered.wait, 1)
            async with runtime._transition:
                queued = asyncio.create_task(runtime.connect())
                closing = asyncio.create_task(runtime.shutdown())
                await asyncio.sleep(0)
                assert runtime.stage == "closing"
                probe_release.set()
                await asyncio.gather(first, queued)
                assert runtime.stage == "closing" and runtime.session is None
            await closing
            assert runtime.stage == "closed"
            connect_sdk.assert_not_called()
            with pytest.raises(SessionStartError, match="退出"):
                await runtime.start_session()
        finally:
            probe_release.set()
            await asyncio.gather(*(task for task in (first, queued, closing) if task is not None))
            await runtime.shutdown()

    asyncio.run(asyncio.wait_for(run(), 4))


def test_cancelled_panic_still_joins_inflight_sdk_and_homes(monkeypatch):
    async def run():
        runtime = BridgeRuntime(EventBus())
        opening, opened, homing, homed = (threading.Event() for _ in range(4))
        mini = Mock()

        def connect_sdk():
            opening.set()
            assert opened.wait(2)
            return mini

        def go_home(*args, **kwargs):
            homing.set()
            assert homed.wait(2)

        mini.goto_target.side_effect = go_home
        monkeypatch.setattr(runtime.daemon, "status", lambda: {"serial": "synthetic"})
        monkeypatch.setattr(runtime, "_connect_sdk", connect_sdk)
        connecting = asyncio.create_task(runtime.connect())
        panic = None
        try:
            assert await asyncio.to_thread(opening.wait, 1)
            async with runtime._transition:
                panic = asyncio.create_task(runtime.stop_session())
                await asyncio.sleep(0)
                panic.cancel()
                await asyncio.sleep(0)
                assert not panic.done()
                with pytest.raises(SessionStartError, match="停止"):
                    await runtime.start_session()
            opened.set()
            assert await asyncio.to_thread(homing.wait, 1)
            assert not panic.done()
            homed.set()
            with pytest.raises(asyncio.CancelledError):
                await panic
            await connecting
            mini.client.disconnect.assert_called_once()
            assert runtime.session is None and runtime.mini is None
        finally:
            opened.set()
            homed.set()
            await asyncio.gather(connecting, *(task for task in (panic,) if task is not None), return_exceptions=True)
            await runtime.shutdown()

    asyncio.run(asyncio.wait_for(run(), 4))
