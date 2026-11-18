"""brain/tts.py — edge-tts 语音合成（MP3 → float32 单声道 16k）。"""

from __future__ import annotations

import asyncio

import edge_tts
import miniaudio
import numpy as np

from robot.audio import SAMPLE_RATE

VOICE = "zh-CN-XiaoxiaoNeural"


class TTS:
    """edge-tts 合成 + miniaudio 解码（解码为 CPU 阻塞，放线程）。"""

    def __init__(self, voice: str = VOICE, sample_rate: int = SAMPLE_RATE) -> None:
        self.voice = voice
        self.sample_rate = sample_rate

    async def synthesize(self, text: str) -> np.ndarray:
        text = text.strip()
        if not text:
            return np.zeros(0, dtype=np.float32)
        mp3 = bytearray()
        comm = edge_tts.Communicate(text, self.voice)
        async for chunk in comm.stream():
            if chunk.get("type") == "audio":
                mp3 += chunk["data"]
        if not mp3:
            return np.zeros(0, dtype=np.float32)
        dec = await asyncio.to_thread(
            miniaudio.decode,
            bytes(mp3),
            output_format=miniaudio.SampleFormat.FLOAT32,
            nchannels=1,
            sample_rate=self.sample_rate,
        )
        return np.asarray(dec.samples, dtype=np.float32)
