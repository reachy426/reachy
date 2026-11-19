"""brain/qwen3_tts.py — Qwen3-TTS-0.6B：中英共用 Vivian，独立 venv 常驻子进程推理。"""
import asyncio
import atexit, base64, json, os, re, subprocess, sys, time
from typing import AsyncIterator
import numpy as np
try:
    from robot.audio import CHUNK_SAMPLES, SAMPLE_RATE
except ImportError:  # worker 跑在独立 venv，无 sounddevice
    CHUNK_SAMPLES, SAMPLE_RATE = 1600, 16000

os.environ.setdefault("HF_HUB_OFFLINE", "1")
REPO_ID = "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice"
_LOCAL_DIR = os.path.expanduser("~/reachy-mini-cli/models/Qwen3-TTS-12Hz-0.6B-CustomVoice")
_VENV_PY = os.path.expanduser("~/qwen-tts-venv/bin/python")
GAP_SAMPLES = int(0.08 * SAMPLE_RATE)
SPEAKER = "Vivian"  # 中英同一人声；日语已停用，残留假名也用她
_VOICES = {"zh": SPEAKER, "en": SPEAKER, "ja": SPEAKER}
_LANGS = {"zh": "Chinese", "en": "English", "ja": "Japanese"}
_KANA = re.compile(r"[\u3040-\u30ff\u31f0-\u31ff]")
_HAN = re.compile(r"[\u4e00-\u9fff]")

def _kind(ch: str) -> str | None:
    return "ja" if _KANA.match(ch) else "han" if _HAN.match(ch) else "en" if (ch.isascii() and ch.isalpha()) else None

def _resample(x: np.ndarray, in_rate: int, out_rate: int = SAMPLE_RATE) -> np.ndarray:
    if in_rate == out_rate or x.size == 0:
        return x.astype(np.float32)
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
    # 只在显式传入或 TTS_REF_AUDIO 时克隆，不自动读 assets/ref.wav（会盖掉 Vivian）
    return (ref_audio or None) if ref_audio is not None else (os.environ.get("TTS_REF_AUDIO") or None)

def _send_line(obj: dict) -> None:
    sys.__stdout__.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.__stdout__.flush()

def _build_model(torch, Qwen3TTSModel, device: str):
    src = _LOCAL_DIR if os.path.isdir(_LOCAL_DIR) else REPO_ID
    m = Qwen3TTSModel.from_pretrained(src, dtype=torch.bfloat16, attn_implementation="sdpa")
    if device == "mps":
        m.model.to("mps")
        m.device = torch.device("mps")
    return m

def _synth_once(m, prompt, lang: str, text: str) -> np.ndarray:
    if prompt is not None:
        wavs, sr = m.generate_voice_clone(text=text, language=_LANGS[lang], voice_clone_prompt=prompt)
    else:
        wavs, sr = m.generate_custom_voice(text=text, speaker=_VOICES[lang], language=_LANGS[lang])
    audio = np.asarray(wavs[0], dtype=np.float32)
    if audio.size:
        peak = float(np.abs(audio).max())
        if peak > 1.0:
            audio = audio / peak
    return _resample(audio, sr)

def _worker_main() -> None:
    sys.stdout = sys.stderr  # 库的 print 走 stderr，stdout 只留给 JSON 协议
    import torch
    from qwen_tts import Qwen3TTSModel
    dev = os.environ.get("QWEN3_TTS_DEVICE") or ("mps" if torch.backends.mps.is_available() else "cpu")
    m = _build_model(torch, Qwen3TTSModel, dev)
    prompt, ra, rt, cancelled = None, None, None, None
    for line in sys.stdin:
        req = json.loads(line)
        kind = req["type"]
        if kind == "init":
            ra, rt = req.get("ref_audio"), req.get("ref_text")
            if ra:
                prompt = m.create_voice_clone_prompt(ra, rt)
            _send_line({"type": "ready", "device": dev})
        elif kind == "synth":
            tid = req["turn_id"]
            try:
                arr = _synth_once(m, prompt, req["lang"], req["text"])
                if not np.isfinite(arr).all() and dev == "mps":
                    dev, m = "cpu", _build_model(torch, Qwen3TTSModel, "cpu")
                    prompt = m.create_voice_clone_prompt(ra, rt) if ra else None
                    arr = _synth_once(m, prompt, req["lang"], req["text"])
            except Exception as exc:  # noqa: BLE001
                _send_line({"type": "error", "turn_id": tid, "error": f"{type(exc).__name__}: {exc}"})
                continue
            if cancelled != tid:
                _send_line({"type": "pcm", "turn_id": tid,
                            "pcm": base64.b64encode(arr.astype(np.float32).tobytes()).decode()})
        elif kind == "cancel":
            cancelled = req["turn_id"]
        elif kind == "shutdown":
            break

_WORKERS: list[subprocess.Popen] = []

def _reap_workers() -> None:
    for p in _WORKERS:
        if p.poll() is not None:
            continue
        try:
            p.stdin.write('{"type": "shutdown"}\n'); p.stdin.flush(); p.wait(timeout=2)
        except Exception:  # noqa: BLE001
            p.terminate(); p.wait(timeout=2)

atexit.register(_reap_workers)

class Qwen3TTS:
    def __init__(self, device: str | None = None, ref_audio: str | None = None,
                 ref_text: str | None = None) -> None:
        self._ref_audio = _resolve_ref(ref_audio)
        self._ref_text = ref_text if ref_text is not None else os.environ.get("TTS_REF_TEXT")
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)  # 隔离主环境锁定的 qwen_tts/transformers
        if device:
            env["QWEN3_TTS_DEVICE"] = device
        self._proc = subprocess.Popen(
            [_VENV_PY, os.path.abspath(__file__)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1, env=env)
        _WORKERS.append(self._proc)
        self._lock = asyncio.Lock()
        self._seq = 0
        self._send({"type": "init", "ref_audio": self._ref_audio, "ref_text": self._ref_text})
        ready = self._read()
        if ready.get("type") != "ready":
            raise RuntimeError(f"TTS worker 初始化失败：{ready}")
        print(f"[TTS] Qwen3-TTS-0.6B worker 就绪(设备={ready.get('device')}，中英={SPEAKER})", flush=True)

    def _send(self, obj: dict) -> None:
        self._proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
        self._proc.stdin.flush()

    def _read(self) -> dict:
        line = self._proc.stdout.readline()
        if not line:
            raise RuntimeError("TTS worker 已退出")
        return json.loads(line)

    async def stream(self, text: str) -> AsyncIterator[np.ndarray]:
        text = text.strip()
        if not text:
            return
        async with self._lock:
            self._seq += 1
            tid = self._seq
            t0, first = time.monotonic(), True
            try:
                for lang, seg in _split_segments(text):
                    await asyncio.to_thread(self._send, {"type": "synth", "turn_id": tid, "lang": lang, "text": seg})
                    resp = await asyncio.to_thread(self._read)
                    if resp.get("type") == "error":
                        print(f"[TTS] 合成失败：{resp.get('error')}", flush=True)
                        break
                    arr = np.frombuffer(base64.b64decode(resp["pcm"]), dtype=np.float32)
                    if arr.size:
                        arr = np.concatenate([arr, np.zeros(GAP_SAMPLES, dtype=np.float32)])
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

if __name__ == "__main__":
    _worker_main()
