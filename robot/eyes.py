"""robot/eyes.py — 本地 ANE 轻量手势识别 + 单帧 JPEG 抓拍（无额外常驻模型）。

手势走 macOS Vision `VNDetectHumanHandPoseRequest`（ANE/CPU），5 FPS 节流由
`FaceTracker` 控制。输出三种指令：open-palm `stop`、`wave`、`thumbs_up`，
带连续帧确认（去抖）与冷却，避免噪声重复触发。纯几何部分可离线单测。
"""

from __future__ import annotations

import base64
import io
import time

from config import config

STOP, WAVE, THUMBS_UP = "stop", "wave", "thumbs_up"

_FINGERS = ("index", "middle", "ring", "little")
_MIN_HAND = 12  # 少于该点数视为检测失败


def _dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


def hand_shape(points: dict[str, tuple[float, float]]) -> str | None:
    """关节名(小写, 去掉 VNHumanHandPose 前缀) → 归一化坐标，原点左下。"""
    if len(points) < _MIN_HAND or "wrist" not in points:
        return None
    wrist = points["wrist"]
    extended = 0
    for finger in _FINGERS:
        tip, pip = points.get(f"{finger}tip"), points.get(f"{finger}pip")
        if tip is None or pip is None:
            continue
        if _dist(tip, wrist) > _dist(pip, wrist) * 1.15:
            extended += 1
    thumb_tip, thumb_ip = points.get("thumbtip"), points.get("thumbip")
    thumb_out = (thumb_tip is not None and thumb_ip is not None
                 and _dist(thumb_tip, wrist) > _dist(thumb_ip, wrist) * 1.10)
    if thumb_out and extended <= 1 and thumb_tip is not None and thumb_tip[1] > wrist[1] + 0.10:
        return THUMBS_UP  # 拇指竖起，其余手指收拢
    if extended >= 4:
        return STOP  # 五指张开/竖掌
    return None


class GestureGate:
    """去抖 + 挥手动量检测 + 冷却；只输出离散指令。"""

    def __init__(self, confirm: int = 2, cooldown: float = 2.0) -> None:
        self.confirm = max(1, confirm)
        self.cooldown = max(0.0, cooldown)
        self._seen = (None, 0)
        self._last = -1e9  # 首次动作不受冷却限制
        self._samples: list[tuple[float, float]] = []
        self._turns = 0
        self._dir = 0

    def push(self, shape: str | None, palm_x: float, now: float) -> str | None:
        self._samples = [(t, x) for t, x in self._samples if now - t <= 1.2] + [(now, palm_x)]
        if shape == STOP:  # 张开手掌左右摆动 → 挥手
            recent = [x for _t, x in self._samples]
            if len(recent) >= 3:
                step = recent[-1] - recent[-2]
                direction = 1 if step > 0.02 else -1 if step < -0.02 else 0
                if direction and self._dir and direction != self._dir:
                    self._turns += 1
                if direction:
                    self._dir = direction
                if self._turns >= 2 and max(recent) - min(recent) >= 0.08:
                    self._turns, self._dir = 0, 0
                    return self._emit(WAVE, now)
            return self._emit(STOP, now)
        same = self._seen[0] == shape and shape is not None
        self._seen = (shape, self._seen[1] + 1 if same else 1)
        if shape is not None and self._seen[1] >= self.confirm:
            self._seen = (shape, 0)
            return self._emit(shape, now)
        return None

    def _emit(self, gesture: str, now: float) -> str | None:
        if now - self._last < self.cooldown:
            return None
        self._last = now
        return gesture


class Eyes:
    """挂在 FaceTracker 上的视觉扩展：手势 + 抓拍。"""

    def __init__(self) -> None:
        self.enabled = config.vision_gestures_enabled
        self.gate = GestureGate()
        self._event: tuple[str, float] | None = None
        self._pixel = None

    # ---- 手势 ----
    def feed(self, Vision, pixel, now: float) -> None:
        self._pixel = pixel  # 保留最近一帧，供 see_camera 抓拍
        if not self.enabled:
            return
        try:
            req = Vision.VNDetectHumanHandPoseRequest.alloc().init()
            req.setMaximumHandCount_(1)
            handler = Vision.VNImageRequestHandler.alloc().initWithCVPixelBuffer_options_(pixel, None)
            handler.performRequests_error_([req], None)
            results = req.results() or []
            points = {}
            if results:
                raw = results[0].recognizedPointsForJointsGroupName_(
                    Vision.VNHumanHandPoseObservationJointsGroupNameAll) or {}
                points = {str(key).lower().replace("vnhlk", ""): (float(p.location.x), float(p.location.y))
                          for key, p in raw.items()}
        except Exception:  # noqa: BLE001 — 单帧/框架缺失不致命
            return
        palm_x = sum(x for x, _y in points.values()) / len(points) if points else 0.0
        gesture = self.gate.push(hand_shape(points), palm_x, now)
        if gesture is not None:
            self._event = (gesture, now)

    def poll(self, now: float) -> str | None:
        """取一次新事件（1.5s 内有效），取后清空避免重复触发。"""
        if self._event is None:
            return None
        gesture, at = self._event
        self._event = None
        return gesture if now - at <= 1.5 else None

    # ---- 抓拍 ----
    def snapshot_jpeg(self, max_side: int = 768, wait: float = 0.6) -> bytes | None:
        """取最近一帧；缓存为空时同步等最多 wait 秒（相机 5FPS，约 0.2s 一帧）。"""
        deadline = time.monotonic() + max(0.0, wait)
        while self._pixel is None and time.monotonic() < deadline:
            time.sleep(0.02)
        pixel = self._pixel
        if pixel is None:
            print(f"[VLM] 抓帧失败：等待 {wait:.1f}s 仍无相机帧"
                  f"（VISION_ENABLED=0 或相机未启动）", flush=True)
            return None
        try:
            return encode_jpeg(_to_image(pixel), max_side=max_side)
        except Exception as exc:  # noqa: BLE001 — 无 pyobjc/PIL/像素格式不匹配时降级
            print(f"[VLM] 抓帧失败：{type(exc).__name__}: {exc}", flush=True)
            return None


def encode_jpeg(image, max_side: int = 768) -> bytes:
    """长边缩到 ≤max_side 后编码 JPEG（质量 80）。"""
    width, height = image.size
    scale = min(1.0, max_side / max(width, height))
    if scale < 1.0:
        image = image.resize((max(1, int(width * scale)), max(1, int(height * scale))))
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=80)
    return buffer.getvalue()


def _to_image(pixel):
    """CVPixelBuffer(BGRA) → PIL Image。"""
    import Quartz
    from PIL import Image

    Quartz.CVPixelBufferLockBaseAddress(pixel, 0)  # ty: ignore[missing-attribute]
    try:
        width = Quartz.CVPixelBufferGetWidth(pixel)  # ty: ignore[missing-attribute]
        height = Quartz.CVPixelBufferGetHeight(pixel)  # ty: ignore[missing-attribute]
        stride = Quartz.CVPixelBufferGetBytesPerRow(pixel)  # ty: ignore[missing-attribute]
        base = Quartz.CVPixelBufferGetBaseAddress(pixel)  # ty: ignore[missing-attribute]
        raw = bytes(base.as_buffer(stride * height))
        return Image.frombuffer("RGBA", (width, height), raw, "raw", "BGRA", stride, 1).convert("RGB")
    finally:
        Quartz.CVPixelBufferUnlockBaseAddress(pixel, 0)  # ty: ignore[missing-attribute]


def data_url(jpeg: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
