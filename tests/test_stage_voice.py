import asyncio
import queue
import threading
from datetime import datetime
from unittest.mock import AsyncMock, Mock

import httpx
import numpy as np
import pytest

from app.fake import FakeMini
from brain import facts
from brain.prosody import VoiceMeter, pitch
from brain.runtime import ReachyFSM, State
from brain.speak import stream_speak
from robot.audio import DuplexAudio


def test_prosody_distinguishes_pitch_accent_and_silence():
    samples = np.arange(960) / 16000
    low = (0.2 * np.sin(2 * np.pi * 102 * samples)).astype(np.float32)
    high = (0.2 * np.sin(2 * np.pi * 280 * samples)).astype(np.float32)
    assert pitch(low) < -0.45 < 0.45 < pitch(high)
    assert pitch(np.zeros_like(low)) == 0
    meter = VoiceMeter()
    assert meter.features(high, 0.3)["accent"] == 1
    assert meter.features(high, 0.3)["accent"] == 0


@pytest.mark.parametrize(("text", "cuts", "queued"), [
    ("小瑞还在把这句话讲完", 0, False), ("小瑞还在把这句讲完", 0, False),
    ("", 0, False), ("你喜欢什么颜色", 0, True), ("请等一下", 1, False),
])
def test_busy_speaker_drops_echo_and_queues_questions(text, cuts, queued):
    async def run():
        stop = asyncio.Event()
        fsm = ReachyFSM(FakeMini())
        fsm.state = State.SPEAKING
        fsm._speech_guard = True
        fsm._note_spoken("小瑞还在把这句话讲完。")
        if cuts:
            fsm.transcripts.put_nowait((None, "已经排队的问题"))
        fsm.capture = Mock()
        samples = [np.full(480, 0.2, dtype=np.float32)] * 14 + [np.zeros(480, dtype=np.float32)] * 24
        clear = Mock()
        checked = asyncio.Event()

        async def read(timeout):
            if samples:
                return samples.pop(0)
            checked.set()
            await stop.wait()
            return None

        async def transcribe(_):
            clear.assert_not_called()
            assert not fsm._interrupt.is_set()
            return text

        vad = Mock(is_speech=lambda audio: float(audio[0]) > 0.1)
        task = asyncio.create_task(fsm.listen_loop(Mock(read=read, clear_spk=clear), vad, vad,
                                                  Mock(transcribe=transcribe), stop))
        await asyncio.wait_for(checked.wait(), 2)
        assert clear.call_count == cuts
        assert fsm.turn_id == cuts
        assert fsm.transcripts.qsize() == int(queued)
        if queued:
            assert fsm.transcripts.get_nowait() == (None, text)
        stop.set()
        await task

    asyncio.run(run())


def test_two_sentences_finish_in_fifo_and_turn_waits_for_last_pcm():
    async def run():
        audio = DuplexAudio.__new__(DuplexAudio)
        audio._spk = queue.Queue()
        audio._lock = threading.Lock()
        audio._partial = np.empty(0, dtype=np.float32)
        audio.fx = None
        events = []

        async def segments(_):
            yield "第一句话应该完整。"
            yield "第二句话应该在后面。"

        async def pcm(text):
            yield np.full(20, 1 if text.startswith("第一") else 2, dtype=np.float32)

        task = asyncio.create_task(stream_speak(
            1, "test", Mock(spec=["stream_sentences"], stream_sentences=segments), Mock(stream=pcm),
            audio, asyncio.Event(), lambda: True, lambda: None, lambda _: None,
            on_playback=lambda phase, **data: events.append((phase, data.get("text"))), await_playback=True))
        async with asyncio.timeout(2):
            while audio._spk.qsize() < 5:
                await asyncio.sleep(0)
        assert not task.done() and not events
        callbacks = []
        assert audio._read_spk(41, callbacks).tolist() == [1] * 20 + [2] * 20 + [0]
        for callback in callbacks:
            callback()
        await asyncio.wait_for(task, 2)
        assert [text for phase, text in events if phase == "caption"] == ["第一句话应该完整。", "第二句话应该在后面。"]

    asyncio.run(run())


def test_questions_wait_in_order_until_current_playback_drains(monkeypatch):
    monkeypatch.setattr("brain.turn.append_turn", Mock())

    async def run():
        stop = asyncio.Event()
        fsm = ReachyFSM(FakeMini())
        audio = DuplexAudio(device=0)
        inputs, sent = ["第一问", "第二问", "第三问"], []

        async def segments(text):
            sent.append(text)
            yield "这是一句完整的回复。"

        async def pcm(_):
            yield np.full(20, len(sent), dtype=np.float32)
        async def wait_for_pcm():
            async with asyncio.timeout(2):
                while audio._spk.qsize() != 3:
                    await asyncio.sleep(0)

        fsm.transcripts.put_nowait((0, inputs[0]))
        responder = asyncio.create_task(fsm.respond_loop(
            audio, Mock(spec=["stream_sentences"], stream_sentences=segments), Mock(stream=pcm), stop))
        try:
            await wait_for_pcm()
            fsm.transcripts.put_nowait((None, inputs[1]))
            fsm.transcripts.put_nowait((None, inputs[2]))
            for index in range(3):
                await wait_for_pcm()
                assert sent == inputs[:index + 1]
                callbacks = []
                assert audio._read_spk(21, callbacks).tolist() == [index + 1] * 20 + [0]
                for callback in callbacks:
                    callback()
        finally:
            responder.cancel()
            await asyncio.gather(responder, return_exceptions=True)

    asyncio.run(run())


def test_date_and_weather_route_before_model_and_offline_is_local(monkeypatch):
    async def run():
        query = facts.FactQueries()
        forecast = AsyncMock(return_value="上海明天晴，最低16度，最高25度。")
        monkeypatch.setattr(facts, "forecast", forecast)
        now = datetime.fromisoformat("2026-12-08T01:10:00+08:00")
        monkeypatch.setenv("REACHY_OFFLINE", "1")
        assert await query.answer("请问今天星期几？", now=now) == "今天是2026年12月8日，星期二。"
        assert await query.answer("现在几点？", now=now) == "现在是1点10分。"
        llm = Mock(spec=["stream_sentences"])
        spoken = []

        async def synth(line):
            spoken.append(line)
            yield np.ones(8, dtype=np.float32)

        async def lookup(text):
            return await query.answer(text, now=now)

        await stream_speak(1, "今天是几号？", llm, Mock(stream=synth), Mock(write=AsyncMock()),
                           asyncio.Event(), lambda: True, lambda: None, lambda _: None, lookup=lookup)
        llm.stream_sentences.assert_not_called()
        assert spoken == ["今天是2026年12月8日，星期二。"]
        assert "offline" in (await query.answer("What's the weather in Paris?") or "")
        forecast.assert_not_called()
        monkeypatch.setenv("REACHY_OFFLINE", "0")
        monkeypatch.setenv("WEB_SEARCH_ENABLED", "1")
        assert await query.answer("明天天气怎么样？") == "你想查哪个城市？"
        assert await query.answer("我在上海。") == forecast.return_value
        forecast.assert_awaited_once_with("上海", 1, True)
        assert await query.answer("今天聊点别的。") is None

    asyncio.run(run())


def test_forecast_uses_coordinates_and_city_timezone(monkeypatch):
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path == "/v1/search":
            assert request.url.params["name"] == "Shanghai"
            return httpx.Response(200, json={"results": [{"name": "Shanghai", "country": "China", "latitude": 31.2, "longitude": 121.4}]})
        assert request.url.params["timezone"] == "auto"
        return httpx.Response(200, json={"daily": {"weather_code": [1, 95], "temperature_2m_min": [11, 13], "temperature_2m_max": [18, 22]}})

    client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(facts.httpx, "AsyncClient", lambda: client)
    text = asyncio.run(facts.forecast("Shanghai", 1, False))
    assert text == "Tomorrow in Shanghai: thunderstorms, 13 to 22 degrees Celsius."
    assert len(calls) == 2
