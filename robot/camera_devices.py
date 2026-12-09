"""Use the same camera discovery and selection for tracking and snapshots."""

import os

from app.media_settings import CAMERA_DEVICE


def camera_devices(AV):
    return AV.AVCaptureDevice.devicesWithMediaType_(AV.AVMediaTypeVideo) or ()


def pick_camera(AV, keywords: list[str], index: int | None):
    devices = camera_devices(AV)
    if uid := os.environ.get(CAMERA_DEVICE):
        # A missing explicit camera must never silently open a different one.
        return next((device for device in devices if device.uniqueID() == uid), None)
    if index is not None and 0 <= index < len(devices):
        return devices[index]
    return next((device for device in devices
                 if any(key.lower() in (device.localizedName() or "").lower() for key in keywords)),
                devices[0] if devices else None)
