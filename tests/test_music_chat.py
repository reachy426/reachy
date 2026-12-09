"""Mac bridge music from idle: captions, typed replies, voice opt-in, no Live."""

import asyncio
from unittest.mock import AsyncMock, Mock

from test_mac_audio_startup import bridge, wait_until

from brain.music import music


def test_standalone_music_uses_local_dialogue_even_when_live_is_selected(monkeypatch):
    monkeypatch.setenv("REACHY_VOICE_BACKEND", "qwen_live")
    monkeypatch.setenv("REACHY_CONSOLE_INTERACTION_STARTUP", "manual")
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)

    async def scenario():
        stt = Mock(transcribe=AsyncMock(return_value="世界上最大的动物是什么？"), last_emotion=None,
                   warmup=AsyncMock())
        runtime, client, _, _ = bridge(monkeypatch, stt=lambda: stt)
        async with client:
            async def chat(text):
                reply = await client.post("/api/actions/chat", json={"text": text})
                assert reply.json() == {"ok": True}

            async def hear(text):
                stt.transcribe.return_value = text
                since = runtime.bus.last_seq
                session.duplex.utterance()
                await wait_until(lambda: any(row["type"] == "dialogue" and row["data"]["phase"] == "transcript"
                                             and row["data"]["text"] == text for row in runtime.bus.since(since)))

            try:
                await client.post("/api/session/audio", json={"available": True})
                reply = await client.post("/api/actions/music", json={"enabled": True})
                assert reply.json()["enabled"]
                session = runtime.session
                await wait_until(lambda: session.snapshot()["ttsReady"])
                assert session.mode == "music" and session.voice_backend == "local"
                live_start = await client.post("/api/session/start", json={"mode": "voice"})
                assert live_start.status_code == 400 and "请先退出音乐模式" in live_start.text
                await hear("你好小瑞，今天天气怎样？")
                assert not session.llm.turns and session.duplex.played == 0
                await chat("世界上最大的动物是什么？")
                await wait_until(lambda: session.duplex.played > 0)
                assert session.llm.turns == ["世界上最大的动物是什么？"]
                assert music.enabled and not music.voice_chat
                await chat("听歌时也跟我聊天")
                assert music.voice_chat
                await wait_until(lambda: not session.fsm._speech_guard and
                                 asyncio.get_running_loop().time() >= session.fsm._guard_until)
                await hear("蓝鲸有多长？")
                await wait_until(lambda: len(session.llm.turns) == 2)
                assert session.llm.turns[-1] == "蓝鲸有多长？"
                assert (await client.post("/api/actions/music", json={"enabled": False})).is_success
                assert (await client.post("/api/actions/music", json={"enabled": True})).is_success
                await wait_until(lambda: session.snapshot()["ttsReady"])
                assert music.enabled and not music.voice_chat
                await hear("再讲讲蓝鲸")
                assert not session.llm.turns
            finally:
                await runtime.shutdown()

    asyncio.run(scenario())


def test_music_keeps_subtitles_and_playback_control_when_tts_fails(monkeypatch):
    monkeypatch.setenv("REACHY_CONSOLE_INTERACTION_STARTUP", "manual")
    next_track = Mock()
    monkeypatch.setattr("brain.music_intent._CONTROL", {"next": next_track})

    async def scenario():
        stt = Mock(transcribe=AsyncMock(return_value="下一首"), last_emotion=None, warmup=AsyncMock())
        runtime, client, _, _ = bridge(monkeypatch, stt=lambda: stt, tts=Mock(side_effect=RuntimeError("no TTS")))
        async with client:
            try:
                await client.post("/api/session/audio", json={"available": True})
                assert (await client.post("/api/actions/music", json={"enabled": True})).is_success
                session = runtime.session
                await wait_until(lambda: session.active)
                assert not session.snapshot()["ttsReady"]
                session.duplex.utterance()
                await wait_until(lambda: next_track.called)
                assert music.enabled and not session.llm.turns
                assert any(row["type"] == "dialogue" and row["data"].get("text") == "下一首"
                           for row in runtime.bus.since())
                assert (await client.post("/api/actions/chat", json={"text": "你好"})).json() == {"ok": False}
            finally:
                await runtime.shutdown()

    asyncio.run(scenario())
