"""PortAudio device discovery shared by the console and its diagnostics."""

import os
import threading

import sounddevice as sd

from app.media_settings import MIC_DEVICE, MIC_ENABLED, OUTPUT_DEVICE, enabled
from config import config

_device_lock = threading.Lock()


def system_devices() -> tuple[int, int]:
    # PortAudio snapshots devices at initialization. Call only with all streams closed.
    with _device_lock:
        sd._terminate()
        sd._initialize()
        mic, speaker = sd.default.device
        devices = sd.query_devices()
        return (
            _resolve(devices, MIC_DEVICE, "max_input_channels", mic) if enabled(MIC_ENABLED) else -1,
            _resolve(devices, OUTPUT_DEVICE, "max_output_channels", speaker),
        )


def _resolve(devices, key: str, channels: str, default: int) -> int:
    if not (name := os.environ.get(key)):
        return default
    matches = [i for i, dev in enumerate(devices) if dev["name"] == name and dev[channels] > 0]
    if len(matches) != 1:
        raise RuntimeError(f"找不到唯一的音频设备：{name}")
    return matches[0]


def query_devices():
    with _device_lock:
        return sd.query_devices()


def reachy_device() -> int | None:
    if config.audio_device_index is not None:
        return config.audio_device_index
    kw = config.audio_device_keyword.lower()
    for idx, dev in enumerate(query_devices()):
        if kw in dev["name"].lower() and dev["max_input_channels"] > 0 and dev["max_output_channels"] > 0:
            return idx
    return None
