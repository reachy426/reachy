"""brain/tts.py — macOS 原生 /usr/bin/say 离线合成（按语种片段切分，并发合成拼接）。"""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import tempfile
import time

import miniaudio
import numpy as np

from robot.audio import SAMPLE_RATE

_VOICE_PREFS = {"zh": ["Tingting", "Sinji", "Meijia"], "en": ["Samantha", "Ava"], "ja": ["Kyoko", "Otoya"]}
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


def _detect_voices() -> dict[str, str]:
    """读取本机语音包，按语种返回第一个可用的 voice 名。"""
    try:
        out = subprocess.run(["/usr/bin/say", "-v", "?"], capture_output=True, text=True, timeout=5).stdout
        names = {line.split()[0] for line in out.splitlines() if line.strip()}
    except (OSError, subprocess.SubprocessError, IndexError):
        names = set()
    voices: dict[str, str] = {}
    for lang, prefs in _VOICE_PREFS.items():
        for p in prefs:
            if p in names:
                voices[lang] = p
                break
    return voices


def _split_segments(text: str) -> list[tuple[str, str]]:
    """按语种切分回复文本，返回 [(lang, 片段), ...]。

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
            segs.append((kind, cur))
            cur = ""
        if k is not None:
            kind = k
        cur += ch
    if cur.strip():
        segs.append((kind or "zh", cur))
    return segs


class TTS:
    """macOS 原生离线 TTS：按语种片段并发合成，拼接为单一音频流。"""

    def __init__(self, sample_rate: int = SAMPLE_RATE) -> None:
        self.sample_rate = sample_rate
        self._voices = _detect_voices()
        print(f"[TTS] 本机语音: {self._voices}", flush=True)

    async def _say_file(self, voice: str | None, text: str) -> np.ndarray:
        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        proc = None
        try:
            cmd = ["/usr/bin/say", "-o", path, "--data-format=LEF32@16000"]
            if voice:
                cmd[1:1] = ["-v", voice]
            cmd.append(text)
            proc = await asyncio.create_subprocess_exec(
                *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
            await proc.wait()
            if proc.returncode != 0:
                return np.zeros(0, dtype=np.float32)

            def _decode() -> np.ndarray:
                dec = miniaudio.decode_file(
                    path,
                    output_format=miniaudio.SampleFormat.FLOAT32,
                    nchannels=1,
                    sample_rate=self.sample_rate,
                )
                return np.asarray(dec.samples, dtype=np.float32)

            return await asyncio.to_thread(_decode)
        except asyncio.CancelledError:
            if proc is not None:
                proc.terminate()
            raise
        finally:
            try:
                os.remove(path)
            except OSError:
                pass

    async def synthesize(self, text: str) -> np.ndarray:
        text = text.strip()
        if not text:
            return np.zeros(0, dtype=np.float32)
        t0 = time.monotonic()
        try:
            parts = await asyncio.gather(*[
                self._say_file(self._voices.get(lang), seg)
                for lang, seg in _split_segments(text)
            ])
            out: list[np.ndarray] = []
            for arr in parts:
                if arr.size:
                    out.append(arr)
                    out.append(np.zeros(GAP_SAMPLES, dtype=np.float32))
            if not out:
                return np.zeros(0, dtype=np.float32)
            out.pop()  # 去掉末尾多余静音
            print(f"[TTS] 本地合成耗时: {time.monotonic() - t0:.1f}s", flush=True)
            return np.concatenate(out)
        except Exception as exc:
            print(f"[TTS] 合成失败({type(exc).__name__})，切回倾听：{exc}", flush=True)
            return np.zeros(0, dtype=np.float32)
