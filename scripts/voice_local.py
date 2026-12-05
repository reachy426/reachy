"""Run the production local VAD/STT/LLM/TTS chain without opening hardware."""
import asyncio
from collections.abc import AsyncGenerator
from contextlib import aclosing, asynccontextmanager
from typing import cast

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


@asynccontextmanager
async def local_models():
    from brain.llm import MLXChat
    from brain.qwen3_tts import _reap_workers
    from brain.stt import STT
    from brain.tts import make_tts

    class TimedChat(MLXChat):
        marks: dict

        async def stream(self, user_text: str):
            async with aclosing(cast("AsyncGenerator[str, None]", super().stream(user_text))) as deltas:
                async for delta in deltas:
                    if delta.strip():
                        self.marks.setdefault("first_token", asyncio.get_running_loop().time())
                    yield delta

    stt = await asyncio.to_thread(STT)
    llm = TimedChat()
    tts = None
    try:
        tts = await asyncio.to_thread(make_tts)
        await llm.warmup()
        yield stt, llm, tts
    finally:
        # Unblock the PCM pipe reader before asyncio joins executor threads.
        if tts is not None and tts._reader is not None:
            tts._reader.cancel()
            await asyncio.gather(tts._reader, return_exceptions=True)
        try:
            await asyncio.to_thread(_reap_workers)
        finally:
            await llm._client.close()


async def run_local(pcm, tail_sample, marks, speaker, models):
    from brain.vad import VAD
    from main import ReachyFSM

    clock = asyncio.get_running_loop().time
    stt, llm, tts = models
    llm.marks = marks
    marks["model"] = llm.model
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
        await speaker.finish()
        return {"input_transcript": text, "output_transcript": " ".join(spoken)}
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        listen.reset()
        speak.reset()
