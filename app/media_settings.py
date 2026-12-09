"""Hardware settings shared by the bridge and capture streams."""

import os

CAMERA_ENABLED = "REACHY_CAMERA_ENABLED"
CAMERA_DEVICE = "REACHY_CAMERA_DEVICE"
MIC_ENABLED = "REACHY_MIC_ENABLED"
MIC_DEVICE = "REACHY_MIC_DEVICE"
OUTPUT_DEVICE = "REACHY_OUTPUT_DEVICE"


def enabled(key: str) -> bool:
    return os.environ.get(key, "1").strip().lower() in ("1", "true", "yes", "on")
