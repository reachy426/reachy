"""The production Live path uses a loopback WebSocket, fake mic and fake speaker."""

import asyncio
import base64
import json
from unittest.mock import AsyncMock, Mock

import numpy as np
import pytest

from app import catalog, console_audio, fake
from app.events import EventBus
from app.live_settings import LIVE_DEFAULTS, LiveConfigurationError, live_options
from app.session import RobotSession
from app.session_launch import SessionStartError
from app.state import BridgeRuntime
from brain.music import music


@pytest.fixture
def live_env(monkeypatch):
    for key in (*LIVE_DEFAULTS, "DASHSCOPE_API_KEY", "REACHY_OFFLINE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("REACHY_VOICE_BACKEND", "qwen_live")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "fake-test-key")
    monkeypatch.setenv("QWEN_LIVE_WORKSPACE_ID", "llm-test")
    monkeypatch.setenv("QWEN_LIVE_REGION", "ap-southeast-1")
    monkeypatch.setenv("QWEN_LIVE_VOICE", "qingyou")
    monkeypatch.setenv("QWEN_LIVE_INSTRUCTIONS", "用粤语回答")
    return monkeypatch

def test_live_configuration_and_catalog(live_env):
    live_env.setattr(catalog, "read_env", dict)
    opts = live_options()
    assert opts.host == "llm-test.ap-southeast-1.maas.aliyuncs.com"
    assert (opts.voice, opts.instructions, opts.minutes) == ("qingyou", "用粤语回答", 15)
    assert opts.api_key not in repr(opts)
    rows = {row["env"]: row for row in catalog.settings_catalog()["items"]}
    assert set(LIVE_DEFAULTS) <= rows.keys()
    assert all(rows[key]["group"] == "voice" and rows[key]["restart"] == "process" for key in LIVE_DEFAULTS)
    assert rows["DASHSCOPE_API_KEY"]["value"] == catalog.SECRET_MASK
    assert rows["DASHSCOPE_API_KEY"]["file_value"] is None
    assert rows["QWEN_LIVE_MAX_SESSION_MINUTES"]["value"] == 15
    for key, value in (("QWEN_LIVE_REGION", "other"), ("QWEN_LIVE_VOICE", "other"),
                       ("QWEN_LIVE_WORKSPACE_ID", "llm-test.example.net"), ("QWEN_LIVE_MAX_SESSION_MINUTES", "0")):
        with pytest.raises(catalog.CatalogError):
            catalog.validate({key: value})

def test_missing_key_fails_before_opening_audio(live_env):
    live_env.delenv("DASHSCOPE_API_KEY")
    audio = Mock()
    session = RobotSession(None, factories={"duplex": audio})
    with pytest.raises(LiveConfigurationError, match="DASHSCOPE_API_KEY"):
        asyncio.run(session.start(mode="voice"))
    audio.assert_not_called()

def test_mac_audio_does_not_autoconnect_live(live_env):
    async def scenario():
        runtime = BridgeRuntime(EventBus(), mac_audio=True)
        launcher = Mock()
        runtime._session_launch.start = launcher
        assert runtime.desired is None
        with pytest.raises(SessionStartError, match="手动启动 Live"):
            await runtime.start_session()
        await runtime.update_audio(True)
        launcher.assert_not_called()
        await runtime.start_session()
        launcher.assert_called_once()
        assert runtime.desired is None
        await runtime.update_audio(False)
        await runtime.update_audio(True)
        launcher.assert_called_once()
        await runtime.shutdown()

    pytest.importorskip("websockets.asyncio.client")
    asyncio.run(scenario())

@pytest.mark.parametrize(("platform", "automatic"), [(False, False), (True, True)])
def test_live_roundtrip_and_barge_in(live_env, platform, automatic):
    if platform:
        live_env.delenv("QWEN_LIVE_WORKSPACE_ID")
    from websockets.asyncio.server import serve

    from brain import live

    async def scenario():
        first, pending, done, closed = (asyncio.Event() for _ in range(4))
        played = []
        hello, stale, reply = 1000, 2000, 3000
        class Audio(fake.FakeDuplex):
            async def write(self, chunk):
                sample = round(float(chunk[0]) * 32768)
                if sample == stale:
                    pending.set()
                    await asyncio.Future()  # barge-in must cancel even a blocked write
                played.append(sample)
                (first if sample == hello else done).set()
        async def handler(ws):
            async def send(kind, **fields):
                await ws.send(json.dumps({"type": kind, **fields}))
            async def audio(sample, start):
                delta = base64.b64encode(np.full(480, sample, dtype="<i2")).decode()
                await send("session.output_audio.delta", delta=delta, start_ms=start, end_ms=start + 20)

            await send("session.created", session={})
            update = json.loads(await ws.recv())["session"]
            assert ws.request.headers["authorization"] == "Bearer fake-test-key"
            assert update["voice"] == "qingyou"
            assert update["instructions"] == "用粤语回答"
            assert update["turn_detection"] == {"type": "duplex"}
            await send("session.updated", session=update)
            frame = json.loads(await ws.recv())
            assert frame["type"] == "session.input_audio.append"
            assert len(base64.b64decode(frame["audio"])) == 960
            await send("session.input_transcript.delta", delta="你好呀", start_ms=30, end_ms=60)
            await audio(hello, 100)
            await first.wait()
            await send("session.output_transcript.delta", delta="机器人第一句", start_ms=100, end_ms=120)
            await send("session.input_transcript.delta", delta="机器人第一句", start_ms=120, end_ms=150)
            await audio(stale, 140)  # echo must not block playback
            await pending.wait()
            await send("session.input_transcript.delta", delta="等一下", start_ms=180, end_ms=220)
            await audio(stale, 160)  # delayed stale chunk must not restart playback
            await send("session.output_transcript.delta", delta="我在听", start_ms=240, end_ms=250)
            await audio(reply, 240)
            async for raw in ws:
                if json.loads(raw)["type"] == "session.close":
                    await send("session.closed", reason="close_requested")
                    closed.set()
                    return
        async with serve(handler, "127.0.0.1", 0) as server:
            port = next(iter(server.sockets)).getsockname()[1]
            connect = live.LiveConnect
            def connect_local(url, **kwargs):
                host = "maas.qianwenaiapi.com" if platform else "llm-test.ap-southeast-1.maas.aliyuncs.com"
                assert url == f"wss://{host}/api-ws/v1/live?model=qwen-audio-3.1-live"
                return connect(f"ws://127.0.0.1:{port}", **kwargs)

            live_env.setattr(live, "LiveConnect", connect_local)
            local_tts = Mock(wraps=fake.FakeTTS)
            bus = EventBus()
            runtime = BridgeRuntime(bus)
            session = RobotSession(None, bus, factories=fake.factories() | {
                "allow_live": True, "duplex": Audio, "tts": local_tts,
            })
            runtime.session = session
            try:
                await session.start(fx="eve_cute")
                assert session.snapshot()["llmEngine"] == "qwen_live"
                assert not session.snapshot()["ttsReady"] and session.duplex.fx is None
                await asyncio.wait_for(done.wait(), 2)
                assert played == [hello, reply]
                phases = {(d["phase"], d.get("text")) for row in bus.since() if row["type"] == "dialogue" and (d := row["data"])}
                assert {("speaking", ""), ("caption", "机器人第一句"), ("interrupted", None)} <= phases
                local_tts.assert_not_called()
                if automatic:
                    music.enter()
                    await console_audio.follow_music(runtime)
                else:
                    assert (await runtime.set_music(True, None))["enabled"]
                assert closed.is_set()  # Join the cloud socket before starting local interaction.
                task = runtime._session_launch._task
                assert task is not None
                await asyncio.wait_for(task, 2)
                assert session.mode == "music" and session.snapshot()["ttsReady"]
                assert music.manual is not automatic
            finally:
                await runtime.shutdown()
            assert closed.is_set()
            assert [(row["data"]["role"], row["data"]["text"]) for row in bus.since()
                    if row["type"] == "transcript"] == [
                ("user", "你好呀"), ("robot", "机器人第一句"), ("user", "等一下"), ("robot", "我在听"),
            ]
            local_tts.assert_called_once()

    pytest.importorskip("websockets.asyncio.server")
    asyncio.run(asyncio.wait_for(scenario(), 5))

def test_cli_stops_while_live_handshake_is_pending(live_env):
    pytest.importorskip("websockets.asyncio.client")
    import main
    from app import session_live

    async def scenario():
        entered, stop = asyncio.Event(), asyncio.Event()
        audio = fake.FakeDuplex()
        async def open_socket():
            entered.set()
            await asyncio.Future()
        socket = Mock(open=AsyncMock(side_effect=open_socket), close=AsyncMock())
        live_env.setattr(session_live, "LiveSession", Mock(return_value=socket))
        live_env.setattr(main, "RobotSession", lambda mini, factories: RobotSession(
            mini, factories=fake.factories() | {"allow_live": True}))
        cli = asyncio.create_task(main._run(None, stop, duplex=audio))
        await entered.wait()
        stop.set()
        await cli
        socket.close.assert_awaited_once()
        assert audio._stop.is_set()
    asyncio.run(asyncio.wait_for(scenario(), 3))
