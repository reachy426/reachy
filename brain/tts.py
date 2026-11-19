"""brain/tts.py — Qwen3-TTS-0.6B 离线三语引擎（流式块输出 + 声音克隆预留）。"""

from __future__ import annotations

import asyncio
import os
import re
import time
from typing import AsyncIterator

import numpy as np
import torch

from robot.audio import CHUNK_SAMPLES, SAMPLE_RATE

# 下载/加载优先走镜像，失败回退官方（镜像当前会 308 跳官方，旧 hub 版本解析报错）
_ENDPOINTS = ("https://hf-mirror.com", "https://huggingface.co")

REPO_ID = "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice"
_LOCAL_DIR = os.path.expanduser("~/reachy-mini-cli/models/Qwen3-TTS-12Hz-0.6B-CustomVoice")
GAP_SAMPLES = int(0.08 * SAMPLE_RATE)  # 片段间 80ms 静音
REF_AUDIO_DEFAULT = "assets/ref.wav"
_VOICES = {"zh": "Vivian", "en": "Ryan", "ja": "Ono_Anna"}
_LANGS = {"zh": "Chinese", "en": "English", "ja": "Japanese"}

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


def _resample(x: np.ndarray, in_rate: int, out_rate: int = SAMPLE_RATE) -> np.ndarray:
    """任意采样率 → 16kHz 线性重采样（无 scipy 依赖）。"""
    if in_rate == out_rate or x.size == 0:
        return x.astype(np.float32)
    n = x.shape[0]
    out_n = max(1, int(n * out_rate / in_rate))
    t_in = np.arange(n, dtype=np.float64) / in_rate
    t_out = np.arange(out_n, dtype=np.float64) / out_rate
    return np.interp(t_out, t_in, x).astype(np.float32)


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
    """Qwen3-TTS-0.6B：CustomVoice 内置音色，预留 ref_audio 声音克隆口子。"""

    def __init__(self, device: str | None = None, ref_audio: str | None = None,
                 ref_text: str | None = None) -> None:
        self._device = device
        self._ref_audio = ref_audio if ref_audio is not None else (
            REF_AUDIO_DEFAULT if os.path.exists(REF_AUDIO_DEFAULT) else None)
        self._ref_text = ref_text if ref_text is not None else os.environ.get("TTS_REF_TEXT")
        self._prompt = None
        self._model = self._load()

    def _build(self, device: str):
        from qwen_tts import Qwen3TTSModel
        # device_map="mps" 会触发 accelerate 的权重解析 bug(pytorch_model.bin 误报)，
        # 改为先无 device_map 加载到 CPU，再显式 .to("mps")。优先本地预下载目录。
        src = _LOCAL_DIR if os.path.isdir(_LOCAL_DIR) else REPO_ID
        m = Qwen3TTSModel.from_pretrained(
            src, dtype=torch.bfloat16, attn_implementation="sdpa")
        if device == "mps":
            m.model.to("mps")
            m.device = torch.device("mps")
        return m

    def _load(self):
        devices = [self._device] if self._device else (
            ["mps", "cpu"] if torch.backends.mps.is_available() else ["cpu"])
        model = None
        last_err: Exception | None = None
        for ep in _ENDPOINTS:
            os.environ["HF_ENDPOINT"] = ep
            for dev in devices:
                try:
                    model = self._build(dev)
                    self._device = dev
                    break
                except Exception as exc:  # noqa: BLE001
                    last_err = exc
                    print(f"[TTS] {ep.split('//')[1]} {dev} 加载失败({type(exc).__name__})，回退", flush=True)
            if model is not None:
                break
        if model is None:
            raise RuntimeError(f"Qwen3-TTS 模型加载失败：{last_err}")
        if self._ref_audio:
            self._prompt = self.create_voice_clone_prompt(self._ref_audio, self._ref_text)
            print("[TTS] 已启用声音克隆:", self._ref_audio, flush=True)
        print(f"[TTS] Qwen3-TTS-0.6B 就绪(设备={self._device})", flush=True)
        return model

    def create_voice_clone_prompt(self, ref_audio: str, ref_text: str | None = None):
        """预计算声音克隆 prompt 的入口（预留扩展口子，后续放 ref.wav 即自动切入）。"""
        return self._model.create_voice_clone_prompt(ref_audio, ref_text)

    def _synth(self, lang: str, text: str) -> np.ndarray:
        """同步合成单段，返回 16kHz float32 单声道。"""
        if self._prompt is not None:
            wavs, sr = self._model.generate_voice_clone(
                text=text, language=_LANGS.get(lang), voice_clone_prompt=self._prompt)
        else:
            wavs, sr = self._model.generate_custom_voice(
                text=text, speaker=_VOICES[lang], language=_LANGS.get(lang))
        audio = np.asarray(wavs[0], dtype=np.float32)
        if audio.size:
            peak = float(np.abs(audio).max())
            if peak > 1.0:
                audio = audio / peak
        if not np.isfinite(audio).all() and self._device == "mps":
            print("[TTS] MPS 音频异常(NaN/Inf)，回退 CPU", flush=True)
            self._model = self._build("cpu")
            self._device = "cpu"
            if self._ref_audio:
                self._prompt = self.create_voice_clone_prompt(self._ref_audio, self._ref_text)
            return self._synth(lang, text)
        return _resample(audio, sr)

    async def stream(self, text: str) -> AsyncIterator[np.ndarray]:
        """异步流式：按语种切分合成，逐块吐出 16kHz float32 单声道 PCM。"""
        text = text.strip()
        if not text:
            return
        t0 = time.monotonic()
        first = True
        try:
            for lang, seg in _split_segments(text):
                arr = await asyncio.to_thread(self._synth, lang, seg)
                if arr.size:
                    arr = np.concatenate([arr, np.zeros(GAP_SAMPLES, dtype=np.float32)])
                if first:
                    first = False
                    print(f"[TTS] Qwen3 首块出声耗时: {time.monotonic() - t0:.1f}s", flush=True)
                for i in range(0, arr.size, CHUNK_SAMPLES):
                    yield np.ascontiguousarray(arr[i:i + CHUNK_SAMPLES])
        except Exception as exc:  # noqa: BLE001
            print(f"[TTS] 合成失败({type(exc).__name__})，切回倾听：{exc}", flush=True)

    async def synthesize(self, text: str) -> np.ndarray:
        """整段合成拼接（兼容旧接口，供无流式调用方）。"""
        out: list[np.ndarray] = []
        async for chunk in self.stream(text):
            out.append(chunk)
        return np.concatenate(out) if out else np.zeros(0, dtype=np.float32)
