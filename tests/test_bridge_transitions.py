"""Bridge lifecycle regressions using synthetic SDK and threaded motion."""

import asyncio
import threading
from unittest.mock import Mock

import httpx
import pytest

from app.bridge import TOKEN, create_app
from app.daemon_supervisor import DaemonError
from app.fake import FakeMini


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
                assert lost["stage"] == "error"
                assert not lost["daemon"]["reachable"] and lost["session"] is None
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
