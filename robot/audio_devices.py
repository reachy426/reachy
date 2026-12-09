"""PortAudio device discovery shared by the console and its diagnostics."""

import threading

import sounddevice as sd

from config import config

_device_lock = threading.Lock()


def system_devices() -> tuple[int, int]:
    # PortAudio snapshots devices at initialization. Call only with all streams closed.
    with _device_lock:
        sd._terminate()
        sd._initialize()
        mic, speaker = sd.default.device
        return mic, speaker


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
