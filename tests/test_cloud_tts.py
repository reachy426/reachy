"""Cloud TTS contracts without provider calls, hardware, or real credentials."""

import asyncio
import base64
import json
from contextlib import aclosing
from unittest.mock import AsyncMock, Mock

import httpx
import numpy as np
import pytest

from app import catalog, fake
from app.events import EventBus
from app.session import RobotSession
from brain import cloud_tts
from brain.cloud_tts import CloudTTS
from brain.tts import (
    FISH_MODELS,
    SEED_TTS,
    TTS_BACKENDS,
    TTSConfigurationError,
    TTSServiceError,
    make_tts,
)


class Body(httpx.AsyncByteStream):
    def __init__(self, *packets: bytes, stall: bool = False, failed: bool = False) -> None:
        self.packets, self.stall, self.failed = packets, stall, failed
        self.closed = False

    async def __aiter__(self):
        for packet in self.packets:
            yield packet
        if self.stall:
            await asyncio.Future()
        if self.failed:
            raise httpx.ReadError("cut after first audio")

    async def aclose(self):
        self.closed = True


def use_transport(monkeypatch, handler):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(cloud_tts.httpx, "AsyncClient", lambda **_: client)


@pytest.fixture(autouse=True)
def online(monkeypatch):
    monkeypatch.setenv("REACHY_OFFLINE", "0")
    monkeypatch.setenv("REACHY_VOICE_BACKEND", "local")


def test_catalog_and_preflight(monkeypatch):
    monkeypatch.setattr(catalog, "read_env", dict)
    for key in ("TTS_BACKEND", "FISH_AUDIO_API_KEY", "SEED_TTS_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    rows = {row["env"]: row for row in catalog.settings_catalog()["items"]}
    assert tuple(rows["TTS_BACKEND"]["choices"]) == TTS_BACKENDS
    assert rows["TTS_BACKEND"]["value"] == "local"
    for key in ("FISH_AUDIO_API_KEY", "SEED_TTS_API_KEY"):
        assert rows[key]["secret"] and rows[key]["file_value"] is None
    store = Mock(return_value=[])
    catalog.apply_values({"TTS_BACKEND": "s3-pro-free", "FISH_AUDIO_API_KEY": "not-written"}, store=store)
    store.assert_called_once_with({"TTS_BACKEND": "s3-pro-free"})
    for env in ("FISH_AUDIO_VOICE_ID", "SEED_TTS_VOICE_ID"):
        with pytest.raises(catalog.CatalogError, match="音色 ID"):
            catalog.validate({env: "http://example.invalid/voice"})
    monkeypatch.setenv("TTS_BACKEND", "s3-pro-free")
    open_audio = Mock()
    with pytest.raises(TTSConfigurationError, match="FISH_AUDIO_API_KEY"):
        asyncio.run(RobotSession(None, factories={"duplex": open_audio}).start())
    open_audio.assert_not_called()


@pytest.mark.parametrize("model", FISH_MODELS)
def test_fish_stream_uses_exact_model_and_reassembles_pcm(monkeypatch, model):
    samples = np.array([-32768, 2000, 32767], dtype="<i2").tobytes()
    body = Body(samples[:3], samples[3:])

    def provider(req):
        assert str(req.url) == "https://api.fish.audio/v1/tts"
        assert req.headers["model"] == model
        assert req.headers["Authorization"] == "Bearer fake-test-key"
        assert json.loads(req.content) == {"text": "你好", "reference_id": "voice_1", "format": "pcm", "sample_rate": 16000}
        return httpx.Response(200, stream=body)

    use_transport(monkeypatch, provider)

    async def run():
        tts = CloudTTS(model, "fake-test-key", "voice_1")
        async with aclosing(tts.stream("你好")) as stream:
            chunks = [chunk async for chunk in stream]
        await tts.close()
        assert (np.concatenate(chunks) * 32768).astype("<i2").tobytes() == samples
        assert body.closed

    asyncio.run(run())


@pytest.mark.parametrize("final", [True, False])
def test_seed_handles_split_jsonl_and_requires_final(monkeypatch, final):
    line = json.dumps({"event": "audio", "audio": base64.b64encode(b"\x00\x40").decode()}).encode()
    close = b'{"event":"final","reason":"TTS_STREAM_FINAL_REASON_CLOSED"}\n' if final else b""
    body = Body(b'{"event":"ready"}\n' + line[:10], line[10:] + b"\n" + close)

    def provider(req):
        assert str(req.url) == "https://voice.cn-beijing.volces.com/api/v3/text-to-speech/voice_3/streaming"
        assert req.headers["X-Api-Key"] == "fake-test-key"
        assert req.headers["X-Request-Id"]
        assert json.loads(req.content) == {"text": "你好", "model_id": "doubao-seed-tts-3.0",
                                           "output_format": {"format": "pcm", "sample_rate": 16000}}
        return httpx.Response(200, stream=body)

    use_transport(monkeypatch, provider)

    async def run():
        tts = CloudTTS(SEED_TTS, "fake-test-key", "voice_3")
        async with aclosing(tts.stream("你好")) as stream:
            np.testing.assert_array_equal(await anext(stream), [0.5])
            with pytest.raises(StopAsyncIteration if final else TTSServiceError):
                await anext(stream)
        await tts.close()
        assert body.closed

    asyncio.run(run())


def test_rate_limit_has_no_retry_or_fallback_and_offline_sends_nothing(monkeypatch):
    provider = Mock(return_value=httpx.Response(429, json={"error": "fake-test-key"}))
    use_transport(monkeypatch, provider)

    async def run():
        tts = CloudTTS("s3-pro-free", "fake-test-key", "voice_1")
        with pytest.raises(TTSServiceError, match="429") as exc:
            await anext(tts.stream("hello"))
        assert "fake-test-key" not in str(exc.value)
        assert provider.call_count == 1
        assert provider.call_args.args[0].headers["model"] == "s3-pro-free"
        monkeypatch.setenv("REACHY_OFFLINE", "1")
        with pytest.raises(TTSServiceError, match="离线"):
            await anext(tts.stream("hello"))
        assert provider.call_count == 1
        await tts.close()

    asyncio.run(run())


def test_session_preview_and_interruption_close_the_http_stream(monkeypatch):
    body = Body(b"\x00\x40", stall=True)
    provider = Mock(side_effect=[httpx.Response(200, content=b"\x00\x40"), httpx.Response(200, stream=body),
                                 httpx.Response(200, stream=Body(b"\x00\x40", failed=True))])
    use_transport(monkeypatch, provider)
    for k, v in {"TTS_BACKEND": "drama-3", "FISH_AUDIO_API_KEY": "fake-test-key", "FISH_AUDIO_VOICE_ID": "voice_1"}.items():
        monkeypatch.setenv(k, v)

    async def run():
        began = asyncio.Event()

        class Speaker(fake.FakeDuplex):
            async def write(self, chunk):
                await super().write(chunk)
                began.set()

        class Chat(fake.FakeLLM):
            async def stream_sentences(self, _text):
                yield "第三句给云端合成。"

        bus = EventBus()
        bus.bind_loop(asyncio.get_running_loop())
        events = bus.subscribe()
        session = RobotSession(None, bus, factories=fake.factories() | {"tts": make_tts, "duplex": Speaker, "chat": Chat})
        await session.start(fx="none")
        try:
            assert session.snapshot()["ttsEngine"] == "drama-3"
            assert await session.say("试听第一句")
            began.clear()
            preview = asyncio.create_task(session.say("试听第二句"))
            await asyncio.wait_for(began.wait(), 1)
            session.fsm.stop_speaking(session.duplex)
            assert not await asyncio.wait_for(preview, 1)
            assert body.closed
            session.fsm.facts.answer = AsyncMock(return_value=None)
            session.fsm.transcripts.put_nowait((None, "再聊一句"))
            async with asyncio.timeout(1):
                while (event := await events.get())["type"] != "error":
                    pass
            assert event["data"]["where"] == "tts" and "网络连接中断" in event["data"]["message"]
            assert session.snapshot()["ttsEngine"] == "drama-3"
            assert json.loads(provider.call_args.args[0].content)["text"] == "第三句给云端合成。"
            assert session.active
        finally:
            await session.stop()

    asyncio.run(asyncio.wait_for(run(), 4))
