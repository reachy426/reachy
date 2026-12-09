"""Hardware-free regressions for volume, agent approval, STT and routing."""

import asyncio
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.bridge import TOKEN, create_app
from app.fake import FakeDuplex
from app.settings_store import patch as save_settings
from brain.chat import HybridChat
from brain.chat_api import CloudClient, LocalClient
from brain.cloud_turn import resilient_cloud
from brain.stt import STT
from brain.stt_sensevoice import parse_result
from config import config
from robot.audio import DuplexAudio

HEAD = {"Authorization": f"Bearer {TOKEN}"}


def test_apply_volume_without_restarting(tmp_path, monkeypatch):
    monkeypatch.setenv("REACHY_OUTPUT_VOLUME", "100")
    path = tmp_path / "settings"
    app = create_app(fake=True, auto_connect=False)
    with TestClient(app) as client, patch("app.api.patch", side_effect=lambda values: save_settings(values, path)):
        client.post("/api/session/connect", headers=HEAD).raise_for_status()
        session = app.state.runtime.session
        duplex = session.duplex = FakeDuplex(gain=0.7)
        for value, expected in [("110", 400), ("0", 200), ("37", 200)]:
            response = client.patch("/api/settings", headers=HEAD, json={"values": {"REACHY_OUTPUT_VOLUME": value}})
            assert response.status_code == expected
        assert response.json()["needsRestart"] == []
        assert session.duplex is duplex and duplex.gain == 0.7 and duplex.output_volume == 0.37
        assert FakeDuplex().output_volume == 0.37
        assert "REACHY_OUTPUT_VOLUME=37" in path.read_text()


def test_output_ramp_to_mute_does_not_attenuate_mic():
    async def run():
        duplex = DuplexAudio(device=0, gain=0.5)
        duplex.output_volume, duplex._output_current = 0, 1
        mic = np.ones((4, 1), dtype=np.float32)
        out = np.zeros_like(mic)
        await duplex.write(np.ones(8, dtype=np.float32))
        duplex._on_audio(mic, out, 4, None, None)
        np.testing.assert_allclose(out[:, 0], [1, 2 / 3, 1 / 3, 0])
        duplex._on_audio(mic, out, 4, None, None)
        assert not out.any()
        frame = await duplex.read(timeout=1)
        assert frame is not None
        np.testing.assert_allclose(frame, [0.5] * 4)

    asyncio.run(run())


def test_speaker_mute_keeps_mic_and_playback_markers():
    async def run():
        duplex = DuplexAudio(device=0, gain=0.5)
        duplex.output_volume = duplex._output_current = 0.4
        duplex.muted = True
        mic = np.ones((4, 1), dtype=np.float32)
        out = np.empty_like(mic)
        played = []
        await duplex.write_marked(np.ones(3, dtype=np.float32), lambda: played.append("caption"))
        await duplex.write_boundary(lambda: played.append("end"))
        duplex._on_audio(mic, out, 4, None, None)
        assert not out.any()
        frame = await duplex.read(timeout=1)
        assert frame is not None
        np.testing.assert_allclose(frame, [0.5] * 4)
        assert played == ["caption", "end"]
        assert duplex.output_volume == 0.4

        duplex.muted = False
        await duplex.write(np.ones(4, dtype=np.float32))
        duplex._on_output(out, 4, None, None)
        np.testing.assert_allclose(out[:, 0], np.linspace(0, 0.4, 4))

    asyncio.run(run())


def test_agent_requires_matching_confirmation_and_cancels_on_offline(monkeypatch):
    monkeypatch.setenv("REACHY_AGENT_ENABLED", "1")
    monkeypatch.setenv("REACHY_OFFLINE", "0")
    with TestClient(create_app(fake=True, auto_connect=False)) as client:
        assert client.get("/api/agents").status_code == 401

        def propose():
            response = client.post("/api/agents/propose", headers=HEAD, json={"provider": "pi", "prompt": "fixture"})
            assert response.json()["job"]["status"] == "pending"
            return response.json()["job"]["id"]

        job_id = propose()
        route = "/api/agents/approve"
        assert client.post(route, headers=HEAD, json={"id": "wrong"}).status_code == 409
        assert client.post(route, headers=HEAD, json={"id": job_id}).json()["job"]["status"] == "done"
        job_id = propose()
        client.post("/api/offline", headers=HEAD, json={"enabled": True}).raise_for_status()
        assert client.get("/api/agents", headers=HEAD).json()["job"]["status"] == "cancelled"
        assert client.post(route, headers=HEAD, json={"id": job_id}).status_code == 409


def test_real_agent_fails_closed_even_if_enabled(monkeypatch):
    monkeypatch.setenv("REACHY_AGENT_ENABLED", "1")
    monkeypatch.setenv("REACHY_OFFLINE", "0")
    with TestClient(create_app(auto_connect=False)) as client:
        state = client.get("/api/agents", headers=HEAD).json()
        assert not state["enabled"] and not any(x["available"] for x in state["providers"])
        assert client.post("/api/agents/propose", headers=HEAD,
                           json={"provider": "pi", "prompt": "fixture"}).status_code == 409


@pytest.mark.parametrize("rejected, text, retries", [(False, "", True), (True, "", False), (False, "你好", False)])
def test_stt_recheck_is_cache_only_and_never_overrides_rejection(monkeypatch, rejected, text, retries):
    monkeypatch.setenv("STT_RECHECK", "1")
    monkeypatch.setenv("STT_INITIAL_PROMPT", "Reachy Mini")

    async def run():
        stt = STT(engine="sensevoice")
        sense = SimpleNamespace(transcribe=AsyncMock(return_value=text), last_emotion=None,
                                last_language_rejected=rejected)
        with patch("brain.stt_sensevoice.SenseVoiceSTT", return_value=sense), patch("brain.stt.WhisperSTT") as cached:
            cached.return_value.transcribe = AsyncMock(return_value="我叫小瑞")
            cached.return_value.last_language_rejected = False
            result = await stt.transcribe(np.ones(16000))
            if retries:
                cached.assert_called_once_with(cached_only=True, initial_prompt="Reachy Mini")
                assert result == "我叫小瑞"
            else:
                cached.assert_not_called()
                assert result == text

    asyncio.run(run())


def test_cantonese_setting_does_not_change_other_language_rejection(monkeypatch):
    monkeypatch.setenv("STT_KEEP_YUE", "0")
    assert parse_result("你好", "", "<|yue|>")[2]
    monkeypatch.setenv("STT_KEEP_YUE", "1")
    assert not parse_result("你好", "", "<|yue|>")[2]
    assert parse_result("こんにちは", "", "<|ja|>")[2]


def test_tool_result_is_reused_when_final_provider_stream_disconnects():
    async def run():
        cloud = Mock(spec=CloudClient)
        cloud.tools.return_value = [{"type": "function"}]
        cloud.search = SimpleNamespace(lookup=AsyncMock(return_value="fixture evidence"))
        requests = []

        async def events(messages, _tools, *, final=False):
            requests.append((messages, final))
            if not final:
                yield {"tool_calls": [{"id": "id1", "function": {
                    "name": "web_search", "arguments": '{"query":"example"}'}}]}
            elif len(requests) == 2:
                raise httpx.ReadError("synthetic disconnect")
            else:
                yield {"content": "基于查到的资料，这是答复。"}

        cloud.events.side_effect = events
        settings = replace(config, cloud_transient_backoff=0.05)
        result = [part async for part in resilient_cloud(cloud, [], settings, False, None)]
        assert result == ["基于查到的资料，这是答复。"]
        cloud.search.lookup.assert_awaited_once_with("example")
        assert requests[1] == requests[2]

    asyncio.run(run())


def test_smart_routes_simple_and_corrective_turns_sequentially():
    async def run():
        local = Mock(spec=LocalClient, model="local")
        terra = Mock(spec=CloudClient, model="terra")
        flash = Mock(spec=CloudClient, model="flash")

        async def reply(_):
            yield "这是测试答复。"

        for client in (local, terra, flash):
            client.stream.side_effect = reply
        chat = HybridChat(mode="smart", local=local, companion=terra, flash=flash)
        for text in ("你好", "明天想出去走走", "不对，请重答"):
            _ = [part async for part in chat.speech_segments(text, lambda: None)]
            if text.startswith("明天"):
                chat.note_heard(text, "原答复已经播出。")
        local.stream.assert_called_once()
        terra.stream.assert_called_once()
        flash.stream.assert_called_once()
        assert "已播出：原答复已经播出。" in flash.stream.call_args.args[0][-1]["content"]

    asyncio.run(run())
