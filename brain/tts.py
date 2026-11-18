"""brain/tts.py — edge-tts 语音合成（MP3 → float32 单声道 16k）。"""

from __future__ import annotations

import asyncio
import re

import edge_tts
import miniaudio
import numpy as np

from robot.audio import SAMPLE_RATE

VOICE = "zh-CN-XiaoxiaoNeural"
VOICE_JA = "ja-JP-NanamiNeural"
VOICE_EN = "en-US-AriaNeural"

_KANA = re.compile(r"[\u3040-\u30ff\u31f0-\u31ff]")  # 平假名 + 片假名
_CJK = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\u31f0-\u31ff]")  # 汉字 + 假名


def _pick_voice(text: str) -> str:
    """按语种选原生音色：含假名→日语；无中日字符→英语；否则中文。"""
    if _KANA.search(text):
        return VOICE_JA
    if not _CJK.search(text):
        return VOICE_EN
    return VOICE


class TTS:
    """edge-tts 合成 + miniaudio 解码（解码为 CPU 阻塞，放线程）。"""

    def __init__(self, voice: str = VOICE, sample_rate: int = SAMPLE_RATE) -> None:
        self.voice = voice
        self.sample_rate = sample_rate

    async def synthesize(self, text: str) -> np.ndarray:
        text = text.strip()
        if not text:
            return np.zeros(0, dtype=np.float32)
        try:
            voice = _pick_voice(text)
            mp3 = bytearray()
            comm = edge_tts.Communicate(text, voice)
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
        except Exception as exc:
            print(f"[TTS] 合成失败({type(exc).__name__})，切回倾听：{exc}", flush=True)
            return np.zeros(0, dtype=np.float32)
