"""brain/tts_worker.py — Qwen3-TTS 独立 venv 子进程：stdin/stdout JSON 协议。

由 brain/qwen3_tts.py 以 `~/mlx-audio-venv/bin/python tts_worker.py` 拉起；
stdout 只写协议行，库的 print 全部改道 stderr。Ctrl-C 干净退出，不打印栈。
"""
from __future__ import annotations

import base64
import json
import pathlib
import queue
import sys
import threading

if (_ROOT := str(pathlib.Path(__file__).resolve().parents[1])) not in sys.path:
    sys.path.insert(0, _ROOT)  # 脚本方式运行时 sys.path[0]=brain/，先插根目录再导 config
import numpy as np

from brain.tts_voice import clone_options, clone_ref, release_cache, synthesis_options
from config import config

CHUNK_SAMPLES, SAMPLE_RATE = 1600, 16000  # 与 robot/audio.py 对齐，不依赖 sounddevice

_MODEL_DIR = config.tts_model_dir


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
    from mlx_audio.tts.utils import load_model  # 仅 worker venv 有 mlx_audio
    model = load_model(pathlib.Path(_MODEL_DIR))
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
                "size": config.tts_model_size, "speaker": config.tts_speaker if ref is None else None})
    def handle(kind, req) -> bool:
        if kind == "shutdown":
            return False
        if kind == "idle":  # 播放完成 → 回空闲态，归还 Metal 缓存
            release_cache(inbox.empty())
            return True
        if kind != "synth":
            return True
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
        return True
    _serve(inbox, handle)


def _serve(inbox: queue.Queue, handle) -> None:
    """取请求直到 shutdown；Ctrl-C 直接干净返回，不打印异常栈。"""
    try:
        while handle(*inbox.get()):
            pass
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    try:
        _worker_main()
    except KeyboardInterrupt:
        pass
    except Exception as exc:  # noqa: BLE001
        _send_line({"type": "error", "error": f"{type(exc).__name__}: {exc}"})
