"""scripts/list_devices.py — 列出可用音频/视频设备，供按名称关键字配置。

用法（运行时 venv）：python scripts/list_devices.py
"""

from __future__ import annotations

from importlib import import_module
from typing import Any, Protocol, cast


class _VideoFramework(Protocol):
    AVCaptureDevice: Any
    AVMediaTypeVideo: str


def _audio() -> None:
    import sounddevice as sd
    print("== 音频设备（sounddevice） ==")
    for i, d in enumerate(sd.query_devices()):
        print(f"  [{i}] {d['name']}  in={d['max_input_channels']} out={d['max_output_channels']}")


def _video() -> None:
    try:
        # PyObjC resolves these Objective-C symbols dynamically.
        AV = cast(_VideoFramework, import_module("AVFoundation"))
    except Exception as exc:  # noqa: BLE001
        print(f"== 相机（AVFoundation） ==\n  pyobjc 不可用：{exc}")
        return
    print("== 相机（AVFoundation） ==")
    devs = AV.AVCaptureDevice.devicesWithMediaType_(AV.AVMediaTypeVideo)
    if not devs:
        print("  （无相机）")
        return
    for i, d in enumerate(devs):
        print(f"  [{i}] {d.localizedName()}")


if __name__ == "__main__":
    _audio()
    _video()
