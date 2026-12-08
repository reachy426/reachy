"""app/frame_grab.py — 单帧抓拍（AVFoundation → JPEG）。

只在 `/api/vision/snapshot` 调用时开一次采集会话，拿到 1 帧立即拆掉，
不与被 FaceTracker 占用的常驻会话抢设备（失败如实返回原因）。
"""

from __future__ import annotations

import threading
import time

from robot.frame import cgimage_jpeg, frame_cgimage


class GrabError(RuntimeError):
    """相机不可用或超时。"""


def _pick_device(AV, keywords: list[str], index: int | None):
    devices = AV.AVCaptureDevice.devicesWithMediaType_(AV.AVMediaTypeVideo)
    if index is not None and 0 <= index < len(devices):
        return devices[index]
    for device in devices:
        name = device.localizedName() or ""
        if any(k.lower() in name.lower() for k in keywords):
            return device
    return devices[0] if devices else None


def grab(keywords: list[str], index: int | None, timeout: float = 3.0) -> bytes:
    """返回 JPEG 字节；失败抛 GrabError（调用方转 503）。"""
    try:
        import AVFoundation as AV
        from libdispatch import DISPATCH_QUEUE_SERIAL, dispatch_queue_create  # ty: ignore[missing-module-member]
    except Exception as exc:  # pyobjc 缺失时明确报错
        raise GrabError(f"pyobjc 不可用：{type(exc).__name__}: {exc}") from exc
    device = _pick_device(AV, keywords, index)
    if device is None:
        raise GrabError("没有可用相机")
    done = threading.Event()
    holder: dict[str, object] = {}

    class _Delegate(AV.NSObject):  # ty: ignore[missing-attribute]
        def captureOutput_didOutputSampleBuffer_fromConnection_(self, _out, sample, _conn):
            if done.is_set():
                return
            pixel = AV.CMSampleBufferGetImageBuffer(sample)  # ty: ignore[missing-attribute]
            if pixel is None:
                return
            try:
                holder["jpeg"] = cgimage_jpeg(frame_cgimage(pixel), max_side=768, quality=80)
            except Exception as exc:  # noqa: BLE001
                holder["error"] = str(exc)
            done.set()

    session = AV.AVCaptureSession.alloc().init()  # ty: ignore[missing-attribute]
    session.setSessionPreset_(AV.AVCaptureSessionPreset640x480)  # ty: ignore[missing-attribute]
    device_input, err = AV.AVCaptureDeviceInput.deviceInputWithDevice_error_(device, None)  # ty: ignore[missing-attribute]
    if device_input is None:
        raise GrabError(f"相机输入创建失败：{err}")
    session.addInput_(device_input)
    output = AV.AVCaptureVideoDataOutput.alloc().init()  # ty: ignore[missing-attribute]
    output.setAlwaysDiscardsLateVideoFrames_(True)
    delegate = _Delegate.alloc().init()
    output.setSampleBufferDelegate_queue_(
        delegate, dispatch_queue_create(b"reachy.grab", DISPATCH_QUEUE_SERIAL))
    session.addOutput_(output)
    session.startRunning()
    try:
        deadline = time.monotonic() + timeout
        while not done.is_set() and time.monotonic() < deadline:
            done.wait(0.1)
    finally:
        session.stopRunning()
    jpeg = holder.get("jpeg")
    if not isinstance(jpeg, bytes):
        detail = holder.get("error")
        raise GrabError(str(detail) if detail else f"{timeout:.0f}s 内没有取到画面")
    return jpeg
