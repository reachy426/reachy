"""Resume a real ASGI WebSocket and exercise the read-only bridge boundaries."""

import asyncio
import json
import os
import stat
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
from fastapi.testclient import TestClient

from app.bridge import TOKEN, create_app

HEADERS = {"Authorization": f"Bearer {TOKEN}"}


def test_resume_returns_every_event_still_retained():
    app = create_app(fake=True, auto_connect=False)
    with TestClient(app, headers=HEADERS) as client:
        bus = app.state.bus
        for index in range(501):
            bus.emit("log", line=f"line {index}")
        state = client.get("/api/state").json()
        with client.websocket_connect(f"/api/events?token={TOKEN}&since=1") as ws:
            first = ws.receive_json()
            assert first["seq"] == 2 and first["replay"]
            assert [ws.receive_json()["seq"] for _ in range(499)] == list(range(3, 502))
            event = bus.emit("log", line="live")
            assert ws.receive_json() == event
        assert state["eventSeq"] == 501
        assert client.get("/api/state").json()["bridgeId"] == state["bridgeId"]


def test_expired_cursor_is_signalled_before_bounded_history():
    app = create_app(fake=True, auto_connect=False)
    with TestClient(app, headers=HEADERS) as client:
        for index in range(900):
            app.state.bus.emit("log", line=f"line {index}")
        with client.websocket_connect(f"/api/events?token={TOKEN}&since=2") as ws:
            event = ws.receive_json()
            assert event["seq"] == 0 and event["type"] == "socket"
            assert event["data"] == {"state": "gap", "oldest": 101, "latest": 900}
            assert ws.receive_json()["seq"] == 101


def test_idle_disconnect_does_not_need_another_event():
    async def exercise():
        app = create_app(fake=True, auto_connect=False)
        incoming: asyncio.Queue = asyncio.Queue()
        outgoing: asyncio.Queue = asyncio.Queue()
        scope = {"type": "websocket", "path": "/api/events", "root_path": "",
                 "query_string": f"token={TOKEN}".encode(), "headers": [], "scheme": "ws",
                 "subprotocols": [], "client": ("127.0.0.1", 5555), "server": ("127.0.0.1", 8765)}
        handler = asyncio.create_task(app(scope, incoming.get, outgoing.put))
        try:
            await incoming.put({"type": "websocket.connect"})
            assert (await asyncio.wait_for(outgoing.get(), 1))["type"] == "websocket.accept"
            await incoming.put({"type": "websocket.disconnect", "code": 1000})
            await asyncio.wait_for(handler, 1)
        finally:
            handler.cancel()
            await asyncio.gather(handler, return_exceptions=True)

    asyncio.run(exercise())


def test_library_scan_does_not_hold_up_state(monkeypatch):
    entered, release = threading.Event(), threading.Event()

    def library():
        entered.set()
        assert release.wait(3)
        return {"emotions": []}

    monkeypatch.setattr("app.catalog.library_catalog", library)
    with TestClient(create_app(fake=True, auto_connect=False), headers=HEADERS) as client, \
            ThreadPoolExecutor(max_workers=2) as pool:
        request = pool.submit(client.get, "/api/catalog/library")
        try:
            assert entered.wait(2)
            state = pool.submit(client.get, "/api/state")
            assert state.result(timeout=1).json()["stage"] == "init"
            assert not request.done()
        finally:
            release.set()
        assert request.result(timeout=2).json() == {"emotions": []}


def test_fake_routes_never_launch_a_lab_or_open_the_camera(monkeypatch):
    def unexpected(*_args, **_kwargs):
        raise AssertionError("fake app attempted device access or a child process")

    app = create_app(fake=True, auto_connect=False)
    monkeypatch.setattr(app.state.labs, "run", unexpected)
    monkeypatch.setattr("app.frame_grab.grab", unexpected)
    with TestClient(app, headers=HEADERS) as client:
        assert client.post("/api/vision/snapshot").status_code == 503
        assert client.post("/api/labs/vision/run").status_code == 400
        assert all(row["blocked"] for row in client.get("/api/labs").json()["labs"])


def test_handshake_is_private_and_first_health_check_already_works(tmp_path):
    path = tmp_path / "handshake.json"
    args = [sys.executable, "-m", "app.bridge", "--fake-mini", "--no-connect", "--handshake", str(path)]
    env = {"PATH": os.defpath, "HOME": str(tmp_path), "MUSIC_META_SOURCE": "off", "HF_HUB_OFFLINE": "1"}
    process = subprocess.Popen(args, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 6
        while not path.exists():
            assert process.poll() is None and time.monotonic() < deadline, "bridge did not become ready"
            time.sleep(.005)
        handshake = json.loads(path.read_text(encoding="utf-8"))
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        with httpx.Client(base_url=f"http://127.0.0.1:{handshake['port']}", trust_env=False, timeout=1) as client:
            response = client.get("/api/health", headers={"Authorization": f"Bearer {handshake['token']}"})
            assert response.status_code == 200 and response.json()["fake"]
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
