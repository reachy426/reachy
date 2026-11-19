"""robot/vision.py — AVFoundation 拉流 + macOS Vision 人脸检测（CPU，无模型下载）。

独立 dispatch 队列后台采集，`latest()` 返回最大人脸归一化偏移 (dx, dy)∈[-1,1]；
丢失超时返回 None。无相机 / pyobjc 缺失 / 未授权 / 配置禁用 → 优雅降级为 no-op。
原点左下（Vision 惯例），dx 右正、dy 上正。
"""

from __future__ import annotations

import threading
import time
from typing import Optional

FACE_DETECTED_SENTINEL = object()


class FaceTracker:
    """后台人脸检测器。available=False 时 latest() 恒 None，release() 为 no-op。"""

    def __init__(self, keywords: list[str], index: Optional[int], fps: int = 5, lost_seconds: float = 2.5) -> None:
        self.available = False
        self._lost_seconds = lost_seconds
        self._interval = 1.0 / max(1, fps)
        self._lock = threading.Lock()
        self._dxdy: Optional[tuple[float, float]] = None
        self._last_seen = 0.0
        self._last_detect = 0.0
        self.frames = 0  # 实际处理（检测）帧数，供自检统计 FPS
        self._session = None
        self._delegate = None
        try:
            import AVFoundation as AV
            import CoreMedia as CM
            import Vision
            from libdispatch import dispatch_queue_create, DISPATCH_QUEUE_SERIAL
        except Exception as exc:  # pyobjc 缺失 → 降级
            print(f"[vision] pyobjc 不可用，视觉注视关闭：{type(exc).__name__}: {exc}", flush=True)
            return
        self._AV, self._CM, self._Vision = AV, CM, Vision
        device = self._pick_device(AV, keywords, index)
        if device is None:
            print("[vision] 未找到可用相机，视觉注视关闭（无相机降级）", flush=True)
            return
        try:
            session = AV.AVCaptureSession.alloc().init()
            session.setSessionPreset_(AV.AVCaptureSessionPreset352x288)  # CIF，压低缓冲/CPU，人脸检测足够
            device_input, err = AV.AVCaptureDeviceInput.deviceInputWithDevice_error_(device, None)
            if device_input is None:
                print(f"[vision] 相机输入创建失败：{err}", flush=True)
                return
            session.addInput_(device_input)
            output = AV.AVCaptureVideoDataOutput.alloc().init()
            output.setAlwaysDiscardsLateVideoFrames_(True)
            self._delegate = _Delegate(self)
            queue = dispatch_queue_create(b"reachy.vision", DISPATCH_QUEUE_SERIAL)
            output.setSampleBufferDelegate_queue_(self._delegate, queue)
            session.addOutput_(output)
        except Exception as exc:  # noqa: BLE001
            print(f"[vision] 相机初始化失败，降级关闭：{type(exc).__name__}: {exc}", flush=True)
            return
        self._session = session
        self.available = True
        print(f"[vision] 相机就绪：{device.localizedName()}（{fps} FPS 节流，Vision 人脸检测）", flush=True)
        threading.Thread(target=self._start, args=(AV, session), daemon=True).start()

    # ---- 设备选择 ----

    def _pick_device(self, AV, keywords: list[str], index: Optional[int]):
        try:
            devices = AV.AVCaptureDevice.devicesWithMediaType_(AV.AVMediaTypeVideo)
        except Exception:  # noqa: BLE001
            return None
        if index is not None and 0 <= index < len(devices):
            return devices[index]
        if keywords:
            for dev in devices:
                name = dev.localizedName() or ""
                if any(k.lower() in name.lower() for k in keywords):
                    return dev
        return devices[0] if devices else None  # 无关键字命中 → 首台相机兜底

    # ---- 采集与检测 ----

    def _start(self, AV, session) -> None:
        try:
            self._ensure_permission(AV)
            session.startRunning()
        except Exception as exc:  # 未授权 / 设备被占用 → 降级
            with self._lock:
                self.available = False
            print(f"[vision] 相机启动失败，降级关闭：{type(exc).__name__}: {exc}", flush=True)

    def _ensure_permission(self, AV) -> None:
        status = AV.AVCaptureDevice.authorizationStatusForMediaType_(AV.AVMediaTypeVideo)
        if status == AV.AVAuthorizationStatusNotDetermined:
            done = threading.Event()
            AV.AVCaptureDevice.requestAccessForMediaType_completionHandler_(
                AV.AVMediaTypeVideo, lambda _ok: done.set())
            done.wait(5.0)

    def _on_frame(self, sample_buffer) -> None:
        now = time.monotonic()
        if now - self._last_detect < self._interval:
            return  # 节流到目标 FPS，未检测的帧直接丢弃
        self._last_detect = now
        self.frames += 1
        try:
            pixel = self._CM.CMSampleBufferGetImageBuffer(sample_buffer)
            if pixel is None:
                return
            request = self._Vision.VNDetectFaceRectanglesRequest.alloc().init()
            handler = self._Vision.VNImageRequestHandler.alloc().initWithCVPixelBuffer_options_(pixel, None)
            handler.performRequests_error_([request], None)
            results = request.results() or []
        except Exception:  # noqa: BLE001 — 单帧失败不致命
            return
        best = None
        for r in results:
            box = r.boundingBox()
            area = float(box.size.width) * float(box.size.height)
            if best is None or area > best[0]:
                best = (area, box)
        with self._lock:
            if best is None:
                return  # 无脸：保留上次偏移，由 latest() 按超时判定丢失
            box = best[1]
            dx = float(box.origin.x) + float(box.size.width) * 0.5
            dy = float(box.origin.y) + float(box.size.height) * 0.5
            self._dxdy = (dx * 2.0 - 1.0, dy * 2.0 - 1.0)
            self._last_seen = now

    # ---- 对外接口 ----

    def latest(self) -> Optional[tuple[float, float]]:
        with self._lock:
            if not self.available or self._dxdy is None:
                return None
            if time.monotonic() - self._last_seen > self._lost_seconds:
                return None  # 丢脸超时 → 平滑归位
            return self._dxdy

    def release(self) -> None:
        session, self._session = self._session, None
        self.available = False
        if session is not None:
            try:
                session.stopRunning()
            except Exception:  # noqa: BLE001
                pass


class _Delegate:
    """AVCaptureVideoDataOutputSampleBufferDelegate 桥接。"""

    def __init__(self, owner: FaceTracker) -> None:
        self._owner = owner

    def captureOutput_didOutputSampleBuffer_fromConnection_(self, _output, sample_buffer, _connection) -> None:
        self._owner._on_frame(sample_buffer)
