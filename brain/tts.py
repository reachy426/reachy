"""brain/tts.py — 默认 Qwen3 Serena（中英同一人声）；TTS_ENGINE=kokoro 时才用 Kokoro。"""

from __future__ import annotations

import asyncio
import os
import queue as _queue
import re
import threading
import time
from typing import AsyncIterator

import numpy as np

from config import config
from robot.audio import CHUNK_SAMPLES, SAMPLE_RATE

# 强制离线：仅用本地 HF 缓存，不联网校验（模型与语音包已预缓存）
os.environ.setdefault("HF_HUB_OFFLINE", "1")
_ESPEAK_BIN = config.espeak_bin
if _ESPEAK_BIN not in os.environ.get("PATH", ""):
    os.environ["PATH"] = f"{_ESPEAK_BIN}:{os.environ.get('PATH', '')}"

REPO_ID = "hexgrad/Kokoro-82M"
DEFAULT_ENGINE = "qwen3"
_SRC_RATE = 24000
GAP_SAMPLES = int(0.08 * SAMPLE_RATE)  # 片段间 80ms 静音，避免拼接生硬
_VOICES = {"zh": "zf_xiaoxiao", "en": "af_heart"}

_PUNCT = set(" \t,.;:!?'\"，。！？、；：")
_HAN = re.compile(r"[\u4e00-\u9fff]")


def _kind(ch: str) -> str | None:
    if _HAN.match(ch):
        return "zh"
    if ch.isascii() and ch.isalpha():
        return "en"
    return None  # 假名等不念（日语已放弃），与 qwen3_tts 同一规则


def _resample(x: np.ndarray, in_rate: int = _SRC_RATE, out_rate: int = SAMPLE_RATE) -> np.ndarray:
    n = x.shape[0]
    out_n = max(1, int(n * out_rate / in_rate))
    t_in = np.arange(n, dtype=np.float64) / in_rate
    t_out = np.arange(out_n, dtype=np.float64) / out_rate
    return np.interp(t_out, t_in, x).astype(np.float32)


def _split_segments(text: str) -> list[tuple[str, str]]:
    """和 qwen3_tts 同规则：汉字→zh、ASCII 字母→en，假名等跳过。"""
    segs: list[tuple[str, str]] = []
    cur = ""
    kind: str | None = None
    for ch in text:
        k = _kind(ch)
        if k is None:
            if kind and (ch in _PUNCT or ch.isdigit()):
                cur += ch
            continue
        if kind is not None and k != kind:
            segs.append((kind, cur))
            cur = ""
        kind = k
        cur += ch
    if cur.strip():
        segs.append((kind or "zh", cur))
    return segs


class KokoroTTS:
    """Kokoro-82M 离线中英引擎：单模型双语共享，按句流水合成（边生边播）。"""

    def __init__(self, sample_rate: int = SAMPLE_RATE) -> None:
        from kokoro import KModel, KPipeline  # 仅在选用 Kokoro 时导入
        self.sample_rate = sample_rate
        model = KModel(repo_id=REPO_ID).to("cpu").eval()
        self._pipes = {
            "zh": KPipeline(lang_code="z", repo_id=REPO_ID, model=model),
            "en": KPipeline(lang_code="a", repo_id=REPO_ID, model=model),
        }
        self._lock = asyncio.Lock()  # 同一实例严格串行
        print("[TTS] Kokoro 离线中英引擎就绪", flush=True)

    def _produce(self, text: str, out: _queue.Queue, stop: threading.Event) -> None:
        """worker 线程：逐句合成入队，句 N+1 合成与句 N 播放并行。"""
        try:
            for lang, seg in _split_segments(text):
                for r in self._pipes[lang](seg, voice=_VOICES[lang]):
                    if stop.is_set():
                        return
                    arr = _resample(r.audio.cpu().numpy().astype(np.float32))
                    if arr.size:
                        out.put(np.concatenate([arr, np.zeros(GAP_SAMPLES, dtype=np.float32)]))
        except Exception as exc:  # noqa: BLE001
            out.put(exc)
        finally:
            out.put(None)

    async def stream(self, text: str) -> AsyncIterator[np.ndarray]:
        """异步流式：逐句吐 16kHz float32 PCM 块；锁内串行，释放即停 worker。"""
        text = text.strip()
        if not text:
            return
        async with self._lock:
            q: _queue.Queue = _queue.Queue(maxsize=8)
            stop = threading.Event()
            worker = threading.Thread(target=self._produce, args=(text, q, stop), daemon=True)
            worker.start()
            t0 = time.monotonic()
            first = True
            try:
                while True:
                    item = await asyncio.to_thread(q.get)
                    if item is None:
                        break
                    if isinstance(item, Exception):
                        print(f"[TTS] 合成失败({type(item).__name__})，切回倾听：{item}", flush=True)
                        break
                    if first:
                        first = False
                        print(f"[TTS] Kokoro 首句出声耗时: {time.monotonic() - t0:.1f}s", flush=True)
                    for i in range(0, item.size, CHUNK_SAMPLES):
                        yield np.ascontiguousarray(item[i:i + CHUNK_SAMPLES])
            finally:
                stop.set()
                worker.join(timeout=1.0)

    async def synthesize(self, text: str) -> np.ndarray:
        out: list[np.ndarray] = []
        async for chunk in self.stream(text):
            out.append(chunk)
        return np.concatenate(out) if out else np.zeros(0, dtype=np.float32)


def make_tts(engine: str | None = None):
    """默认 Qwen3 Serena。TTS_ENGINE=kokoro 时才加载 Kokoro。"""
    engine = (engine or os.environ.get("TTS_ENGINE") or DEFAULT_ENGINE).lower()
    if engine == "kokoro":
        return KokoroTTS()
    from brain.qwen3_tts import Qwen3TTS  # 懒加载
    return Qwen3TTS()
