"""A cloud miss falls back once, remembers the choice, and never replays speech."""

import asyncio
from contextlib import aclosing
from unittest.mock import AsyncMock, Mock

import httpx
import numpy as np
import pytest

from app import fake, settings_store, tts_fallback
from app.events import EventBus
from app.session import RobotSession
from app.tts_fallback import StickyTTS
from brain import cloud_tts
from brain.tts import SEED_TTS, TTSServiceError, make_tts
from config import _load_dotenv


@pytest.fixture
def prefs(monkeypatch, tmp_path):
    path = tmp_path / "test-settings"
    monkeypatch.setattr(settings_store, "ENV_PATH", path)
    monkeypatch.setenv("REACHY_VOICE_BACKEND", "local")
    monkeypatch.setenv("REACHY_OFFLINE", "0")
    monkeypatch.setenv("TTS_BACKEND", "s3-pro-free")
    settings_store.patch({"TTS_BACKEND": "s3-pro-free", "OTHER_SETTING": "unchanged"})
    return path


class QuietThenHang(httpx.AsyncByteStream):
    closed = False

    async def __aiter__(self):
        yield bytes(960)
        await asyncio.Future()

    async def aclose(self):
        self.closed = True


@pytest.mark.parametrize("backend", ["s3-pro-free", SEED_TTS])
def test_session_times_out_after_silence_plays_same_text_once_and_remembers(monkeypatch, prefs, backend):
    assert tts_fallback.FIRST_AUDIO_TIMEOUT == 5.0
    monkeypatch.setattr(tts_fallback, "FIRST_AUDIO_TIMEOUT", 0.05)
    monkeypatch.setenv("TTS_BACKEND", backend)
    settings_store.patch({"TTS_BACKEND": backend})
    prefix = "SEED_TTS" if backend == SEED_TTS else "FISH_AUDIO"
    monkeypatch.setenv(f"{prefix}_API_KEY", "synthetic-key")
    monkeypatch.setenv(f"{prefix}_VOICE_ID", "synthetic-voice")
    body = QuietThenHang()

    class SeedHang(QuietThenHang):
        async def __aiter__(self):
            yield b'{"event":"ready"}\n{"event":"audio","audio":"AAA="}\n'
            await asyncio.Future()

    if backend == SEED_TTS:
        body = SeedHang()
    provider = Mock(return_value=httpx.Response(200, stream=body))
    client = httpx.AsyncClient(transport=httpx.MockTransport(provider))
    monkeypatch.setattr(cloud_tts.httpx, "AsyncClient", lambda **_: client)
    spoken = []

    class Local:
        close = AsyncMock()

        async def stream(self, text):
            assert body.closed  # Cancel the cloud request before local playback starts.
            spoken.append(text)
            yield np.full(480, 0.25, dtype=np.float32)

    local_factory = Mock(return_value=Local())
    monkeypatch.setattr("app.session_voice.make_local_tts", local_factory)

    async def run():
        bus = EventBus()
        session = RobotSession(None, bus, factories=fake.factories() | {"tts": make_tts})
        await session.start(fx="none")
        try:
            assert session.snapshot()["ttsEngine"] == backend
            assert await session.say("第一句")
            assert session.duplex.played == 480  # Silent cloud PCM was not queued.
            assert session.snapshot()["ttsEngine"] == "local"
            assert await session.say("第二句")
            assert spoken == ["第一句", "第二句"]
            provider.assert_called_once()
            assert len([e for e in bus.since() if e["type"] == "tts"]) == 1
        finally:
            await session.stop()
        local_factory.assert_called_once()
        local_factory.return_value.close.assert_awaited_once()
        assert settings_store.read_env() == {"TTS_BACKEND": "local", "OTHER_SETTING": "unchanged"}
        monkeypatch.delenv("TTS_BACKEND")
        _load_dotenv(prefs)
        assert settings_store.current("TTS_BACKEND") == "local"
        # An explicit new preference takes effect on the next process launch.
        settings_store.patch({"TTS_BACKEND": backend})
        monkeypatch.delenv("TTS_BACKEND")
        _load_dotenv(prefs)
        assert settings_store.current("TTS_BACKEND") == backend

    asyncio.run(asyncio.wait_for(run(), 4))


def test_interrupted_before_first_audio_keeps_cloud_choice(prefs):
    async def run():
        entered = asyncio.Event()

        async def silence(_text):
            entered.set()
            await asyncio.Future()
            yield np.zeros(8)

        load = AsyncMock()
        tts = StickyTTS(Mock(engine="s3-pro-free", stream=silence), load, Mock())
        async with aclosing(tts.stream("打断")) as stream:
            task = asyncio.create_task(anext(stream))
            await entered.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        load.assert_not_awaited()
        assert tts.engine == settings_store.current("TTS_BACKEND") == "s3-pro-free"

    asyncio.run(asyncio.wait_for(run(), 2))


def test_early_error_does_not_overwrite_new_cloud_choice(prefs):
    async def no_audio(_text):
        if False:
            yield np.zeros(8)
        raise TTSServiceError("HTTP 401")

    async def run():
        settings_store.patch({"TTS_BACKEND": SEED_TTS})
        notify = Mock()
        load = AsyncMock(side_effect=RuntimeError("local worker missing"))
        tts = StickyTTS(Mock(engine="s3-pro-free", stream=no_audio), load, notify)
        with pytest.raises(TTSServiceError, match="已切回本地"):
            await anext(tts.stream("试听"))
        assert tts.engine == "local"
        assert settings_store.read_env()["TTS_BACKEND"] == SEED_TTS
        assert "HTTP 401" in notify.call_args.kwargs["message"]

    asyncio.run(run())
