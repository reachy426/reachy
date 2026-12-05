"""Silero ONNX frame VAD; speech/silence runs are counted by the caller."""
from __future__ import annotations

import time
from functools import lru_cache
from pathlib import Path

import numpy as np

from config import config
from robot.audio import FRAME_SAMPLES, SAMPLE_RATE, rms

MODEL_URL = (
    "https://raw.githubusercontent.com/snakers4/silero-vad/v6.2.1/"
    "src/silero_vad/data/silero_vad.onnx"
)
_CONTEXT = 64
_WINDOW = 512
_HISTORY = _CONTEXT + _WINDOW - FRAME_SAMPLES
_RATE = np.array(SAMPLE_RATE, dtype=np.int64)
_THRESHOLDS = (0.35, 0.40, 0.45, 0.50)


@lru_cache(maxsize=2)
def _load_session(path: Path):
    if not path.is_file():
        raise FileNotFoundError(f"缺少 Silero VAD 模型：{path}；下载 {MODEL_URL} 或设置 VAD_MODEL")
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.inter_op_num_threads = options.intra_op_num_threads = 1
    return ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])


class VAD:
    """One decision per 480-sample mic frame, using a trailing 512-sample window."""

    def __init__(self, mode: int = 3, energy_threshold: float = 0.013) -> None:
        if mode not in range(4):
            raise ValueError("VAD mode must be 0–3")
        self._threshold = _THRESHOLDS[mode]
        self.energy_threshold = energy_threshold
        self._session = _load_session(Path(config.vad_model).expanduser())
        self._input = np.zeros((1, _CONTEXT + _WINDOW), dtype=np.float32)
        self.reset()

    def reset(self) -> None:
        self._input.fill(0)
        self._state = np.zeros((2, 1, 128), dtype=np.float32)

    def is_speech(self, frame: np.ndarray) -> bool:
        x = np.asarray(frame, np.float32)
        if x.shape != (FRAME_SAMPLES,):
            raise ValueError(f"VAD expects {FRAME_SAMPLES} mono samples at {SAMPLE_RATE}Hz")
        # The first 64 samples precede the current window, not the previous ONNX call.
        # 480 new samples leave 32 samples of overlap; there is no extra wait or hangover.
        audible = bool(np.isfinite(x).all() and rms(x) >= self.energy_threshold)
        if audible:
            self._input[:, :_HISTORY] = self._input[:, -_HISTORY:]
            np.clip(x, -1, 1, out=self._input[0, _HISTORY:])
        else:
            self._input.fill(0)  # Run the RNN even on quiet frames; don't freeze state.
        out, self._state = self._session.run(None, {"input": self._input, "state": self._state, "sr": _RATE})
        return audible and bool(out.item() >= self._threshold)


async def calibrate(mic, seconds: float = 0.5, floor: float = 0.002, multiplier: float = 2.5) -> VAD:
    """Sample ambient noise from a running mic; keep quiet during calibration."""
    frames = []
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        frame = await mic.read(timeout=0.05)
        if frame is not None:
            frames.append(rms(frame))
    noise_rms = float(np.mean(frames)) if frames else 0.0008
    return VAD(mode=3, energy_threshold=max(floor, multiplier * noise_rms))
