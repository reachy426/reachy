"""robot/vision.py — AVFoundation 拉流 + macOS Vision 人脸/猫检测（CPU，无模型下载）。

独立 dispatch 队列后台采集，`latest()` 返回最大人脸归一化偏移 (dx, dy)∈[-1,1]；
丢失超时返回 None。无相机 / pyobjc 缺失 / 未授权 / 配置禁用 → 优雅降级为 no-op。
原点左下（Vision 惯例），dx 右正、dy 上正。
"""

from __future__ import annotations

import threading
import time

from robot.eyes import Eyes

_MOVE = 0.08  # 归一化坐标上的位移，小于此视为抖动


def _offset(box) -> tuple[float, float]:
    return ((float(box.origin.x) + float(box.size.width) * 0.5) * 2.0 - 1.0,
            (float(box.origin.y) + float(box.size.height) * 0.5) * 2.0 - 1.0)


def _largest(results):
    best = None
    for r in results:
        box = r.boundingBox()
        area = float(box.size.width) * float(box.size.height)
        if best is None or area > best[0]:
            best = (area, box)
    return None if best is None else best[1]


def _is_cat(result) -> bool:
    return any("cat" in str(lb.identifier()).lower() for lb in (result.labels() or []))


def _moved(prev: tuple[float, float] | None, pos: tuple[float, float]) -> bool:
    return prev is not None and abs(pos[0] - prev[0]) + abs(pos[1] - prev[1]) >= _MOVE


class FaceTracker:
    """后台人脸检测器。available=False 时 latest() 恒 None，release() 为 no-op。"""

    def __init__(self, keywords: list[str], index: int | None, fps: int = 5, lost_seconds: float = 2.5) -> None:
        self.available = False
        self._lost_seconds = lost_seconds
        self._interval = 1.0 / max(1, fps)
        self._lock = threading.Lock()
        self._dxdy: tuple[float, float] | None = None
        self._last_seen = 0.0
        self._last_detect = 0.0
        self._cat: tuple[float, float] | None = None
        self._cat_prev: tuple[float, float] | None = None
        self._cat_seen = 0.0
        self._cat_until = 0.0
        self._logged, self._eyes = "", Eyes()
        self.frames = 0  # 实际处理（检测）帧数，供自检统计 FPS
        self._session = None
        self._delegate = None
        try:
            import AVFoundation as AV
            import CoreMedia as CM
            import Vision
            from libdispatch import DISPATCH_QUEUE_SERIAL, dispatch_queue_create  # ty: ignore[missing-module-member]
        except Exception as exc:  # noqa: BLE001 — pyobjc 缺失 → 降级
            print(f"[vision] pyobjc 不可用，视觉注视关闭：{type(exc).__name__}: {exc}", flush=True)
            return
        self._CM, self._Vision = CM, Vision
        device = self._pick_device(AV, keywords, index)
        if device is None:
            print("[vision] 未找到可用相机，视觉注视关闭（无相机降级）", flush=True)
            return
        try:
            session = AV.AVCaptureSession.alloc().init()  # ty: ignore[missing-attribute]
            session.setSessionPreset_(AV.AVCaptureSessionPreset352x288)  # CIF，压低缓冲/CPU，人脸检测足够  # ty: ignore[missing-attribute]
            device_input, err = AV.AVCaptureDeviceInput.deviceInputWithDevice_error_(device, None)  # ty: ignore[missing-attribute]
            if device_input is None:
                print(f"[vision] 相机输入创建失败：{err}", flush=True)
                return
            session.addInput_(device_input)
            output = AV.AVCaptureVideoDataOutput.alloc().init()  # ty: ignore[missing-attribute]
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

    def _pick_device(self, AV, keywords: list[str], index: int | None):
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
        except Exception as exc:  # noqa: BLE001 — 未授权/设备被占用 → 降级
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
            pixel = self._CM.CMSampleBufferGetImageBuffer(sample_buffer)  # ty: ignore[missing-attribute]
            if pixel is None:
                return
            self._eyes.feed(self._Vision, pixel, now)  # 手势 + 最近一帧（供 see_camera）
            face_req = self._Vision.VNDetectFaceRectanglesRequest.alloc().init()  # ty: ignore[missing-attribute]
            animal = None
            reqs = [face_req]
            if hasattr(self._Vision, "VNRecognizeAnimalsRequest"):
                animal = self._Vision.VNRecognizeAnimalsRequest.alloc().init()
                reqs.append(animal)
            handler = self._Vision.VNImageRequestHandler.alloc().initWithCVPixelBuffer_options_(pixel, None)  # ty: ignore[missing-attribute]
            handler.performRequests_error_(reqs, None)
            faces = face_req.results() or []
            animals = animal.results() if animal is not None else []
        except Exception:  # noqa: BLE001 — 单帧失败不致命
            return
        face = _largest(faces)
        cat = _largest([r for r in (animals or []) if _is_cat(r)])
        with self._lock:
            if face is not None:
                self._dxdy = _offset(face)
                self._last_seen = now
            if cat is not None:
                pos = _offset(cat)
                if _moved(self._cat_prev, pos):
                    self._cat_until = now + 1.2  # 这一下动过，头有时间转过去
                self._cat_prev = pos
                if now < self._cat_until:
                    self._cat, self._cat_seen = pos, now

    # ---- 对外接口 ----

    def _target(self) -> tuple[tuple[float, float] | None, str]:
        with self._lock:
            now = time.monotonic()
            face = self._dxdy if self.available and self._dxdy is not None and now - self._last_seen <= self._lost_seconds else None
            cat = self._cat if self._cat is not None and now - self._cat_seen <= self._lost_seconds and now < self._cat_until else None
            return (face, "face") if face is not None else ((cat, "cat") if cat is not None else (None, ""))

    def latest_kind(self) -> str:
        """当前目标类型："face" / "cat" / ""（宠物模式据此分流表情）。"""
        return self._target()[1]

    def latest(self) -> tuple[float, float] | None:
        """人脸优先；没有人时，才看正在动的猫。"""
        target, kind = self._target()
        if kind != self._logged:
            self._logged = kind
            if kind:
                print("[vision] 看到人脸" if kind == "face" else "[vision] 看到移动的猫", flush=True)
        return target

    def release(self) -> None:
        session, self._session = self._session, None
        self.available = False
        if session is not None:
            try:
                session.stopRunning()
            except Exception:  # noqa: BLE001, S110
                pass


class _Delegate:
    """AVCaptureVideoDataOutputSampleBufferDelegate 桥接。"""

    def __init__(self, owner: FaceTracker) -> None:
        self._owner = owner

    def captureOutput_didOutputSampleBuffer_fromConnection_(self, _output, sample_buffer, _connection) -> None:
        self._owner._on_frame(sample_buffer)
