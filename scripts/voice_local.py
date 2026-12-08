"""Run the production local VAD/STT/LLM/TTS chain without opening hardware."""
import asyncio
import os
from contextlib import aclosing, asynccontextmanager, contextmanager
from dataclasses import replace
from unittest.mock import patch

import numpy as np

from scripts.voice_replay import replay


class ReplayDuplex:
    def __init__(self, speaker):
        self.mic = asyncio.Queue(maxsize=64)
        self.speaker = speaker
        self.is_playing = False  # Single prerecorded prompt; no acoustic feedback.

    async def read(self, timeout):
        try:
            return await asyncio.wait_for(self.mic.get(), timeout)
        except TimeoutError:
            return None

    async def feed(self, pcm):
        await self.mic.put(np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768)

    async def write(self, audio):
        pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
        await self.speaker.write_pcm(pcm)

    def clear_spk(self):
        self.speaker.clear()


class TimedLLM:
    """Transparent proxy: records TTFT at the first visible segment."""

    def __init__(self, inner, marks):
        self._inner, self._marks = inner, marks

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def _timed(self, agen):
        async def run():
            async with aclosing(agen) as stream:
                async for seg in stream:
                    if seg.strip():
                        self._marks.setdefault("first_token", asyncio.get_running_loop().time())
                    yield seg
        return run()

    def stream(self, text):
        return self._timed(self._inner.stream(text))

    def stream_sentences(self, text):
        return self._timed(self._inner.stream_sentences(text))

    def speech_segments(self, text, on_visible, *, on_search=None):
        return self._timed(self._inner.speech_segments(text, on_visible, on_search=on_search))


@contextmanager
def _settings(llm_mode: str):
    from config import config

    settings = replace(config, llm_mode=llm_mode)
    with patch.dict(os.environ, {"LLM_MODE": llm_mode}), patch("brain.chat_api.config", settings), \
            patch("brain.chat.config", settings), patch("brain.tts_voice.config", settings):
        yield settings


@asynccontextmanager
async def local_models(llm_mode: str = "local"):
    from brain.chat_api import make_chat
    from brain.qwen3_tts import _reap_workers
    from brain.stt import STT
    from brain.tts import make_tts

    if llm_mode == "cloud" and not os.environ.get("DEEPSEEK_API_KEY", "").strip():
        raise RuntimeError("--llm-mode cloud 需要 DEEPSEEK_API_KEY")
    stt = await asyncio.to_thread(STT)
    llm = tts = None
    try:
        tts = await asyncio.to_thread(make_tts)
        with _settings(llm_mode):
            llm = make_chat()
            await llm.warmup()
            try:
                yield stt, llm, tts
            finally:
                await llm.close()
    finally:
        # Unblock the PCM pipe reader before asyncio joins executor threads.
        if tts is not None and tts._reader is not None:
            tts._reader.cancel()
            await asyncio.gather(tts._reader, return_exceptions=True)
        await asyncio.to_thread(_reap_workers)


async def run_local(pcm, tail_sample, marks, speaker, models):
    from brain.vad import VAD
    from main import ReachyFSM

    clock = asyncio.get_running_loop().time
    stt, llm, tts = models
    llm = TimedLLM(llm, marks)
    marks["model"] = getattr(llm, "model", "")
    duplex = ReplayDuplex(speaker)
    fsm, stop = ReachyFSM(None), asyncio.Event()
    spoken = []

    class TimedSTT:
        async def transcribe(self, audio):
            marks.setdefault("endpoint", clock())
            text = await stt.transcribe(audio)
            marks["stt_done"] = clock()
            return text

    class TimedTTS:
        async def stream(self, text):
            spoken.append(text)
            marks.setdefault("first_sentence", clock())
            async with aclosing(tts.stream(text)) as chunks:
                async for chunk in chunks:
                    if chunk.size:
                        marks.setdefault("first_pcm", clock())
                    yield chunk

    async def send():
        await replay(pcm, duplex.feed, marks, tail_sample)

    listen, speak = VAD(energy_threshold=0.013), VAD(energy_threshold=0.048)
    tasks = [asyncio.create_task(job) for job in (
        send(), fsm.listen_loop(duplex, listen, speak, TimedSTT(), stop),
    )]
    try:
        turn, text = await fsm.transcripts.get()
        await fsm._generate_and_speak(turn, text, llm, TimedTTS(), duplex, stop)
        marks["engine"] = getattr(llm, "engine", "")
        await speaker.finish()
        return {"input_transcript": text, "output_transcript": " ".join(spoken)}
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        listen.reset()
        speak.reset()
