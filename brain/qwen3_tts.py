"""brain/qwen3_tts.py — Qwen3-TTS-0.6B-8bit (mlx-audio)：中英共用 Serena，句内流式，独立 venv 常驻子进程。"""
import asyncio
import atexit, base64, json, os, pathlib, queue, re, subprocess, sys, threading, time
from typing import AsyncIterator
if (_ROOT := str(pathlib.Path(__file__).resolve().parents[1])) not in sys.path:
    sys.path.insert(0, _ROOT)  # worker 子进程以脚本运行(sys.path[0]=brain/)，先插根目录再导 config
import numpy as np
from config import config
CHUNK_SAMPLES, SAMPLE_RATE = 1600, 16000  # 与 robot/audio.py 对齐，避免 worker 依赖 sounddevice

os.environ.setdefault("HF_HUB_OFFLINE", "1")
_MODEL_DIR = config.tts_model_dir
_VENV_PY = config.mlx_audio_venv_py
STREAM_INTERVAL = 0.32  # 每块约 0.32s 音频（12.5Hz 下 ~4 token）
SPEAKER = "Serena"  # 中英同一人声；日语已停用，残留假名也用她
_VOICES = {"zh": SPEAKER, "en": SPEAKER, "ja": SPEAKER}
_LANGS = {"zh": "Chinese", "en": "English", "ja": "Japanese"}
_KANA = re.compile(r"[\u3040-\u30ff\u31f0-\u31ff]")
_HAN = re.compile(r"[\u4e00-\u9fff]")

def _kind(ch: str) -> str | None:
    return "ja" if _KANA.match(ch) else "han" if _HAN.match(ch) else "en" if (ch.isascii() and ch.isalpha()) else None

def _resample(x: np.ndarray, in_rate: int, out_rate: int = SAMPLE_RATE) -> np.ndarray:
    if in_rate == out_rate or x.size == 0:  return x.astype(np.float32)
    n = x.shape[0]
    out_n = max(1, int(n * out_rate / in_rate))
    t_in = np.arange(n, dtype=np.float64) / in_rate
    t_out = np.arange(out_n, dtype=np.float64) / out_rate
    return np.interp(t_out, t_in, x).astype(np.float32)

def _split_segments(text: str) -> list[tuple[str, str]]:
    marks = [_kind(c) for c in text]
    i, n = 0, len(marks)
    while i < n:
        if marks[i] in ("ja", "han"):
            j, kana = i, False
            while j < n and marks[j] in ("ja", "han"):
                kana = kana or marks[j] == "ja"
                j += 1
            marks[i:j] = ["ja" if kana else "zh"] * (j - i)
            i = j
        else:
            i += 1
    segs, cur, kind = [], "", None
    for c, k in zip(text, marks):
        if k is not None and kind is not None and k != kind:
            segs.append((kind, cur)); cur = ""
        if k is not None:
            kind = k
        cur += c
    if cur.strip():
        segs.append((kind or "zh", cur))
    return segs

def _resolve_ref(ref_audio: str | None) -> str | None:
    # 只在显式传入或 TTS_REF_AUDIO 时克隆，不自动读 assets/ref.wav（会盖掉 Serena）
    return (ref_audio or None) if ref_audio is not None else (os.environ.get("TTS_REF_AUDIO") or None)

def _send_line(obj: dict) -> None:
    sys.__stdout__.write(json.dumps(obj, ensure_ascii=False) + "\n"); sys.__stdout__.flush()

def _worker_main() -> None:
    sys.stdout = sys.stderr  # 库的 print 走 stderr，stdout 只留给 JSON 协议
    from mlx_audio.tts.utils import load_model
    model = load_model(_MODEL_DIR)
    cancelled, inbox = set(), queue.Queue()
    def _reader() -> None:
        for line in sys.stdin:
            try: req = json.loads(line)
            except Exception: continue  # noqa: BLE001
            cancelled.add(req["turn_id"]) if req["type"] == "cancel" else inbox.put((req["type"], req))
    threading.Thread(target=_reader, daemon=True).start()
    _send_line({"type": "ready", "model": _MODEL_DIR})
    while True:
        kind, req = inbox.get()
        if kind == "shutdown":
            break
        if kind != "synth":
            continue
        tid, lang, text = req["turn_id"], req["lang"], req["text"]
        try:
            gen = model.generate_custom_voice(
                text=text, speaker=SPEAKER, language=_LANGS[lang],
                stream=True, streaming_interval=STREAM_INTERVAL)
            for r in gen:
                if tid in cancelled:
                    break
                audio = _resample(np.array(r.audio, dtype=np.float32), r.sample_rate, SAMPLE_RATE)
                _send_line({"type": "pcm", "turn_id": tid,
                            "pcm": base64.b64encode(audio.astype(np.float32).tobytes()).decode()})
            _send_line({"type": "done", "turn_id": tid})
        except Exception as exc:  # noqa: BLE001
            _send_line({"type": "error", "turn_id": tid, "error": f"{type(exc).__name__}: {exc}"})
            _send_line({"type": "done", "turn_id": tid})

_WORKERS: list[subprocess.Popen] = []

def _reap_workers() -> None:
    for p in _WORKERS:
        if p.poll() is None:
            try:
                p.stdin.write('{"type": "shutdown"}\n'); p.stdin.flush(); p.wait(timeout=2)
            except Exception:  # noqa: BLE001
                p.terminate(); p.wait(timeout=2)

atexit.register(_reap_workers)

class Qwen3TTS:
    def __init__(self) -> None:
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)  # 隔离主环境锁定的依赖
        env.setdefault("HF_HUB_OFFLINE", "1")
        self._proc = subprocess.Popen(
            [_VENV_PY, os.path.abspath(__file__)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1, env=env)
        _WORKERS.append(self._proc)
        self._lock = asyncio.Lock()
        self._seq = 0
        self._q: asyncio.Queue = asyncio.Queue(maxsize=8)  # 有界缓冲 ~2.5s，靠管道背压
        self._reader = None
        ready = json.loads(self._read_line())
        if ready.get("type") != "ready":
            raise RuntimeError(f"TTS worker 初始化失败：{ready}")
        print(f"[TTS] Qwen3-TTS-0.6B-8bit mlx worker 就绪(stream={STREAM_INTERVAL}s，中英={SPEAKER})", flush=True)

    def _send(self, obj: dict) -> None:
        self._proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
        self._proc.stdin.flush()

    def _read_line(self) -> str:
        line = self._proc.stdout.readline()
        if not line:
            raise RuntimeError("TTS worker 已退出")
        return line

    async def _read_loop(self) -> None:
        while True:
            try:
                msg = json.loads(await asyncio.to_thread(self._read_line))
            except Exception as exc:  # noqa: BLE001
                print(f"[TTS] worker 流断开({type(exc).__name__})：{exc}", flush=True)
                await self._q.put((None, None, f"{type(exc).__name__}: {exc}"))
                return
            tid, t = msg.get("turn_id"), msg.get("type")
            if t == "pcm":
                arr = np.frombuffer(base64.b64decode(msg["pcm"]), dtype=np.float32)
                await self._q.put((tid, arr, None))
            else:
                await self._q.put((tid, None, None if t == "done" else msg.get("error", t)))

    def _drop(self, tid: int) -> None:
        while True:
            try:
                t2, arr, err = self._q.get_nowait()
                if t2 != tid:  self._q.put_nowait((t2, arr, err)); break
            except asyncio.QueueEmpty:
                break

    async def stream(self, text: str) -> AsyncIterator[np.ndarray]:
        text = text.strip()
        if not text:
            return
        if self._reader is None:
            self._reader = asyncio.create_task(self._read_loop())
        async with self._lock:
            self._seq += 1
            tid = self._seq
            t0, first = time.monotonic(), True
            try:
                for lang, seg in _split_segments(text):
                    await asyncio.to_thread(self._send, {"type": "synth", "turn_id": tid, "lang": lang, "text": seg})
                    while True:
                        t2, arr, err = await self._q.get()
                        if t2 is None or err:
                            print(f"[TTS] 合成失败：{err}", flush=True)
                            return
                        if t2 != tid:
                            continue
                        if arr is None:
                            break
                        if first:
                            first = False
                            print(f"[TTS] Qwen3 首块出声耗时: {time.monotonic() - t0:.1f}s", flush=True)
                        for i in range(0, arr.size, CHUNK_SAMPLES):
                            yield np.ascontiguousarray(arr[i:i + CHUNK_SAMPLES])
            except Exception as exc:  # noqa: BLE001
                print(f"[TTS] 合成失败({type(exc).__name__})，切回倾听：{exc}", flush=True)
            finally:
                try:
                    await asyncio.to_thread(self._send, {"type": "cancel", "turn_id": tid})
                except Exception:  # noqa: BLE001
                    pass
                self._drop(tid)

if __name__ == "__main__":
    try:
        _worker_main()
    except Exception as exc:  # noqa: BLE001 — 缺依赖/模型加载失败给父进程明确报错
        _send_line({"type": "error", "error": f"{type(exc).__name__}: {exc}"})
