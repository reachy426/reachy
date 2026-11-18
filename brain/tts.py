"""brain/tts.py — edge-tts 多语种语音合成（按语种片段切分，原生音色拼接）。"""

from __future__ import annotations

import asyncio
import re

import edge_tts
import miniaudio
import numpy as np

from robot.audio import SAMPLE_RATE

VOICE_ZH = "zh-CN-XiaoxiaoNeural"
VOICE_JA = "ja-JP-NanamiNeural"
VOICE_EN = "en-US-AriaNeural"
GAP_SAMPLES = int(0.08 * SAMPLE_RATE)  # 片段间 80ms 静音，避免拼接生硬

_KANA = re.compile(r"[\u3040-\u30ff\u31f0-\u31ff]")  # 平假名 + 片假名
_HAN = re.compile(r"[\u4e00-\u9fff]")                # 汉字


def _kind(ch: str) -> str | None:
    """单字符初分类：ja(假名)/han(汉字待定)/en(拉丁)；标点/数字/空白返回 None。"""
    if _KANA.match(ch):
        return "ja"
    if _HAN.match(ch):
        return "han"
    if ch.isascii() and ch.isalpha():
        return "en"
    return None


def _voice_for(kind: str) -> str:
    return {"ja": VOICE_JA, "zh": VOICE_ZH, "en": VOICE_EN}[kind]


def _split_segments(text: str) -> list[tuple[str, str]]:
    """按语种切分回复文本，返回 [(voice, 片段), ...]。

    汉字按上下文消歧：与假名同处一个连续 CJK 段则判日文，否则判中文。
    """
    marks = [_kind(ch) for ch in text]
    n = len(marks)
    i = 0
    while i < n:
        if marks[i] in ("ja", "han"):
            j = i
            has_kana = False
            while j < n and marks[j] in ("ja", "han"):
                has_kana = has_kana or marks[j] == "ja"
                j += 1
            label = "ja" if has_kana else "zh"
            for k in range(i, j):
                marks[k] = label
            i = j
        else:
            i += 1
    segs: list[tuple[str, str]] = []
    cur = ""
    kind: str | None = None
    for ch, k in zip(text, marks):
        if k is not None and kind is not None and k != kind:
            segs.append((_voice_for(kind), cur))
            cur = ""
        if k is not None:
            kind = k
        cur += ch
    if cur.strip():
        segs.append((_voice_for(kind or "zh"), cur))
    return segs


class TTS:
    """按语种片段分别合成，再拼接为单一音频流。"""

    def __init__(self, sample_rate: int = SAMPLE_RATE) -> None:
        self.sample_rate = sample_rate

    async def _synth_one(self, text: str, voice: str) -> bytes:
        mp3 = bytearray()
        comm = edge_tts.Communicate(text, voice)
        async for chunk in comm.stream():
            if chunk.get("type") == "audio":
                mp3 += chunk["data"]
        return bytes(mp3)

    async def synthesize(self, text: str) -> np.ndarray:
        text = text.strip()
        if not text:
            return np.zeros(0, dtype=np.float32)
        try:
            parts: list[np.ndarray] = []
            for voice, seg in _split_segments(text):
                mp3 = await self._synth_one(seg, voice)
                if not mp3:
                    continue
                dec = await asyncio.to_thread(
                    miniaudio.decode,
                    mp3,
                    output_format=miniaudio.SampleFormat.FLOAT32,
                    nchannels=1,
                    sample_rate=self.sample_rate,
                )
                parts.append(np.asarray(dec.samples, dtype=np.float32))
                parts.append(np.zeros(GAP_SAMPLES, dtype=np.float32))
            if not parts:
                return np.zeros(0, dtype=np.float32)
            if parts and parts[-1].size == GAP_SAMPLES:
                parts.pop()  # 去掉末尾多余静音
            return np.concatenate(parts)
        except Exception as exc:
            print(f"[TTS] 合成失败({type(exc).__name__})，切回倾听：{exc}", flush=True)
            return np.zeros(0, dtype=np.float32)
