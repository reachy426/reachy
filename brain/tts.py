"""brain/tts.py — Kokoro-82M 离线三语合成（按语种切分，24kHz→16kHz 重采样拼接）。"""

from __future__ import annotations

import asyncio
import os
import re
import time

import numpy as np

from robot.audio import SAMPLE_RATE

# 强制离线：仅用本地 HF 缓存，不联网校验（模型与语音包已预缓存）
os.environ.setdefault("HF_HUB_OFFLINE", "1")
# 兼容 Homebrew espeak-ng（英语 G2P fallback 依赖）
_ESPEAK_BIN = "/opt/homebrew/bin"
if _ESPEAK_BIN not in os.environ.get("PATH", ""):
    os.environ["PATH"] = f"{_ESPEAK_BIN}:{os.environ.get('PATH', '')}"

from kokoro import KModel, KPipeline  # noqa: E402  须在环境变量设置后导入

REPO_ID = "hexgrad/Kokoro-82M"
_SRC_RATE = 24000
GAP_SAMPLES = int(0.08 * SAMPLE_RATE)  # 片段间 80ms 静音，避免拼接生硬
_VOICES = {"zh": "zf_xiaoxiao", "en": "af_heart", "ja": "jf_alpha"}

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


def _resample(x: np.ndarray, in_rate: int = _SRC_RATE, out_rate: int = SAMPLE_RATE) -> np.ndarray:
    """24kHz → 16kHz 线性重采样（无 scipy 依赖）。"""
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
    """Kokoro-82M 离线三语引擎：三语共享同一权重，按语种切分合成后拼接。"""

    def __init__(self, sample_rate: int = SAMPLE_RATE) -> None:
        self.sample_rate = sample_rate
        model = KModel(repo_id=REPO_ID).to("cpu").eval()  # 共享单模型，省 ~2/3 内存
        self._pipes = {
            "zh": KPipeline(lang_code="z", repo_id=REPO_ID, model=model),
            "en": KPipeline(lang_code="a", repo_id=REPO_ID, model=model),
            "ja": KPipeline(lang_code="j", repo_id=REPO_ID, model=model),
        }
        print("[TTS] Kokoro 离线三语引擎就绪", flush=True)

    def _synth(self, lang: str, text: str) -> np.ndarray:
        """同步合成单段，返回 16kHz float32 单声道。"""
        pipe = self._pipes[lang]
        parts = [r.audio.cpu().numpy() for r in pipe(text, voice=_VOICES[lang])]
        if not parts:
            return np.zeros(0, dtype=np.float32)
        return _resample(np.concatenate(parts).astype(np.float32))

    async def synthesize(self, text: str) -> np.ndarray:
        text = text.strip()
        if not text:
            return np.zeros(0, dtype=np.float32)
        t0 = time.monotonic()
        try:
            out: list[np.ndarray] = []
            for lang, seg in _split_segments(text):
                arr = await asyncio.to_thread(self._synth, lang, seg)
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
