"""Shared 16 kHz recording clock and bounded software speaker for voice probes."""
import asyncio
import wave
from pathlib import Path

import numpy as np

RATE, FRAME = 16_000, 480
TAIL = bytes(3 * RATE * 2)


def load_wav(path: Path) -> bytes:
    with wave.open(str(path), "rb") as wav:
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, RATE):
            raise ValueError("WAV must be 16 kHz, mono PCM16")
        pcm = wav.readframes(wav.getnframes())
    if not pcm or len(pcm) % 2:
        raise ValueError("WAV must contain complete PCM16 samples")
    return pcm


async def replay(pcm, send, marks, tail_sample):
    clock = asyncio.get_running_loop().time
    start = clock()
    marks["replay_start"] = start
    marks["user_tail"] = start + tail_sample / RATE
    audio = pcm + TAIL
    for i in range(0, len(audio), FRAME * 2):
        block = audio[i:i + FRAME * 2]
        await asyncio.sleep(max(0, start + (i + len(block)) / (2 * RATE) - clock()))
        await send(block.ljust(FRAME * 2, b"\0"))


class Speaker:
    def __init__(self, marks):
        self.marks = marks
        self.queue = asyncio.Queue(maxsize=8)
        self.reply = bytearray()

    async def write_pcm(self, pcm):
        for i in range(0, len(pcm), FRAME * 2):
            await self.queue.put(pcm[i:i + FRAME * 2])

    async def consume(self):
        clock = asyncio.get_running_loop().time
        due = 0.0
        while (block := await self.queue.get()) is not None:
            now = clock()
            if any(block):
                self.marks.setdefault("first_sound", now)
            self.reply.extend(block)
            due = max(due, now) + len(block) / (RATE * 2)
            await asyncio.sleep(max(0, due - clock()))

    async def finish(self):
        await self.queue.put(None)

    def clear(self):
        while not self.queue.empty():
            self.queue.get_nowait()

    def save(self, path):
        with wave.open(str(path), "wb") as wav:
            wav.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            wav.writeframes(self.reply)
