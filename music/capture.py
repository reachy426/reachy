"""music/capture.py — MUSIC_AUDIO_DEVICE（如 BlackHole）独立采音，仅供 DSP。

与语音麦克风解耦：44.1/48kHz 独立输入 → 线性重采样到 16kHz → 480 样本帧
喂给 AudioDsp。任何失败都返回 None，DSP 退回 Reachy 麦克风。
"""

from __future__ import annotations

import time

import numpy as np

FRAME = 480
TARGET_RATE = 16000


def resample_16k(samples: np.ndarray, rate: int) -> np.ndarray:
    if rate == TARGET_RATE or samples.size == 0:
        return np.asarray(samples, dtype=np.float32)
    n_out = max(1, int(samples.size * TARGET_RATE / rate))
    t_in = np.arange(samples.size, dtype=np.float64) / rate
    t_out = np.arange(n_out, dtype=np.float64) / TARGET_RATE
    return np.interp(t_out, t_in, samples).astype(np.float32)


class ExternalCapture:
    def __init__(self, device: str, dsp) -> None:
        self.device = device
        self.dsp = dsp
        self._stream = None
        self._buffer = np.zeros(0, dtype=np.float32)

    def start(self) -> bool:
        try:
            import sounddevice as sd
        except Exception as exc:  # noqa: BLE001 — 无 sounddevice 时退回麦克风
            print(f"[GROOVE] BlackHole 采音不可用({type(exc).__name__})，退回麦克风", flush=True)
            return False
        try:
            index = next((i for i, d in enumerate(sd.query_devices())
                          if d["max_input_channels"] > 0
                          and self.device.lower() in str(d["name"]).lower()), None)
            if index is None:
                print(f"[GROOVE] 未找到采音设备 {self.device!r}，退回麦克风", flush=True)
                return False
            rate = int(sd.query_devices(index)["default_samplerate"] or 44100)
            self._stream = sd.InputStream(device=index, channels=1, samplerate=rate,
                                          dtype="float32", blocksize=1024,
                                          callback=lambda data, *_: self._on_audio(data, rate))
            self._stream.start()
            print(f"[GROOVE] 独立采音：{self.device} @ {rate}Hz（不占语音麦克风）", flush=True)
            return True
        except Exception as exc:  # noqa: BLE001
            print(f"[GROOVE] 采音启动失败({type(exc).__name__})，退回麦克风", flush=True)
            return False

    def _on_audio(self, data, rate: int) -> None:
        mono = np.asarray(data, dtype=np.float32).reshape(-1)
        self._buffer = np.concatenate((self._buffer, resample_16k(mono, rate)))
        while self._buffer.size >= FRAME:
            frame, self._buffer = self._buffer[:FRAME], self._buffer[FRAME:]
            self.dsp.feed(frame, time.monotonic())

    def stop(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:  # noqa: BLE001, S110 — 关闭失败不阻塞退出
                pass
            self._stream = None


def start_capture(device: str, dsp) -> ExternalCapture | None:
    if not device:
        return None
    capture = ExternalCapture(device, dsp)
    return capture if capture.start() else None
