"""brain/qwen3_tts.py — Qwen3-TTS-0.6B-8bit：中英都用 Serena，句内流式。"""
import asyncio
import atexit
import base64
import json
import os
import pathlib
import queue
import subprocess
import sys
import threading
import time
from collections.abc import AsyncIterator

if (_ROOT := str(pathlib.Path(__file__).resolve().parents[1])) not in sys.path:
    sys.path.insert(0, _ROOT)  # worker 子进程以脚本运行(sys.path[0]=brain/)，先插根目录再导 config
import numpy as np

from brain.tts_voice import clone_options, clone_ref, release_cache, synthesis_options
from config import config

CHUNK_SAMPLES, SAMPLE_RATE = 1600, 16000  # 与 robot/audio.py 对齐，避免 worker 依赖 sounddevice

_MODEL_DIR = config.tts_model_dir
_VENV_PY = config.mlx_audio_venv_py


def _resample(x: np.ndarray, in_rate: int, out_rate: int = SAMPLE_RATE) -> np.ndarray:
    if in_rate == out_rate or x.size == 0:  return x.astype(np.float32)
    n = x.shape[0]
    out_n = max(1, int(n * out_rate / in_rate))
    t_in = np.arange(n, dtype=np.float64) / in_rate
    t_out = np.arange(out_n, dtype=np.float64) / out_rate
    return np.interp(t_out, t_in, x).astype(np.float32)

def _send_line(obj: dict) -> None:
    out = sys.__stdout__
    assert out is not None
    print(json.dumps(obj, ensure_ascii=False), file=out, flush=True)

def _worker_main() -> None:
    sys.stdout = sys.stderr  # 库的 print 走 stderr，stdout 只留给 JSON 协议
    from mlx_audio.tts.utils import load_model  # ty: ignore[import-not-found] — isolated worker venv
    model = load_model(_MODEL_DIR)
    ref = ref_text = None
    if config.tts_voice_mode == "clone":
        ref, ref_text = clone_ref(model)  # 启动预热，之后每轮零额外延迟
    cancelled, inbox = set(), queue.Queue()
    def _reader() -> None:
        for line in sys.stdin:
            try: req = json.loads(line)
            except json.JSONDecodeError: continue
            cancelled.add(req["turn_id"]) if req["type"] == "cancel" else inbox.put((req["type"], req))
    threading.Thread(target=_reader, daemon=True).start()
    _send_line({"type": "ready", "model": _MODEL_DIR, "voice": config.tts_voice_mode,
                "size": config.tts_model_size})
    while True:
        kind, req = inbox.get()
        if kind == "shutdown":
            break
        if kind == "idle":  # 播放完成 → 回空闲态，归还 Metal 缓存
            release_cache(inbox.empty())
            continue
        if kind != "synth":
            continue
        tid, text = req["turn_id"], req["text"]
        try:
            if ref is None:
                gen = model.generate_custom_voice(**synthesis_options(text))
            else:
                gen = model.generate(**clone_options(text, ref, ref_text or ""))
            for r in gen:
                if tid in cancelled:
                    break
                audio = _resample(np.array(r.audio, dtype=np.float32), r.sample_rate, SAMPLE_RATE)
                _send_line({"type": "pcm", "turn_id": tid,
                            "pcm": base64.b64encode(audio.astype(np.float32).tobytes()).decode()})
            _send_line({"type": "done", "turn_id": tid})
        except Exception as exc:  # noqa: BLE001
            _send_line({"type": "error", "turn_id": tid, "error": f"{type(exc).__name__}: {exc}"})
        finally:
            _send_line({"type": "done", "turn_id": tid})
_WORKERS: list[subprocess.Popen] = []

def _stop_worker(p: subprocess.Popen) -> None:
    if p.poll() is None and p.stdin is not None:
        try:
            print('{"type": "shutdown"}', file=p.stdin, flush=True)
            p.wait(timeout=2)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            p.kill()
            p.wait()


@atexit.register
def _reap_workers() -> None:
    for worker in _WORKERS:
        _stop_worker(worker)

class Qwen3TTS:
    def __init__(self) -> None:
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)  # 隔离主环境锁定的依赖
        env.setdefault("HF_HUB_OFFLINE", "1")
        self._proc = subprocess.Popen(
            [_VENV_PY, os.path.abspath(__file__)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1, env=env)
        assert self._proc.stdin is not None and self._proc.stdout is not None
        self._stdin, self._stdout = self._proc.stdin, self._proc.stdout
        _WORKERS.append(self._proc)
        self._lock = asyncio.Lock()
        self._seq = 0
        self._q: asyncio.Queue = asyncio.Queue(maxsize=8)  # 有界缓冲 ~2.5s，靠管道背压
        self._reader = None
        ready = json.loads(self._read_line())
        if ready.get("type") != "ready":
            raise RuntimeError(f"TTS worker 初始化失败：{ready}")
        print(f"[TTS] Qwen3-TTS-{ready.get('size', '0.6b')}-8bit 就绪"
              f"(中英={'clone' if ready.get('voice') == 'clone' else 'Serena'})", flush=True)

    def _send(self, obj: dict) -> None:
        self._stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
        self._stdin.flush()

    def _read_line(self) -> str:
        line = self._stdout.readline()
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
    async def close(self) -> None:
        if self._reader is not None:
            self._reader.cancel()
            await asyncio.gather(self._reader, return_exceptions=True)
        await asyncio.to_thread(_stop_worker, self._proc)

    async def stream(self, text: str) -> AsyncIterator[np.ndarray]:
        text = text.strip()
        if not text:
            return
        if self._reader is None:
            self._reader = asyncio.create_task(self._read_loop())
        async with self._lock:
            self._seq += 1
            tid = self._seq
            t0, first, played = time.monotonic(), True, False
            try:
                await asyncio.to_thread(self._send, {"type": "synth", "turn_id": tid, "text": text})
                while True:
                    t2, arr, err = await self._q.get()
                    if t2 is None or err:
                        print(f"[TTS] 合成失败：{err}", flush=True)
                        return
                    if t2 != tid:
                        continue
                    if arr is None:
                        played = True
                        break
                    if first:
                        first = False; print(f"[TTS] Qwen3 首块出声耗时: {time.monotonic() - t0:.1f}s", flush=True)
                    for i in range(0, arr.size, CHUNK_SAMPLES):
                        yield np.ascontiguousarray(arr[i:i + CHUNK_SAMPLES])
            except Exception as exc:  # noqa: BLE001
                print(f"[TTS] 合成失败({type(exc).__name__})，切回倾听：{exc}", flush=True)
            finally:
                try:
                    await asyncio.to_thread(self._send, {"type": "cancel", "turn_id": tid})
                except (OSError, ValueError): pass
                self._drop(tid)
                if played:  # 全部 PCM 已交给播放线程 → 通知 worker 回收显存
                    try:
                        await asyncio.to_thread(self._send, {"type": "idle"})
                    except (OSError, ValueError):
                        pass
if __name__ == "__main__":
    try: _worker_main()
    except Exception as exc:  # noqa: BLE001
        _send_line({"type": "error", "error": f"{type(exc).__name__}: {exc}"})
