"""Read-only cumulative bridge counters; sampled only by the monitor client."""

import asyncio
import resource
import sys
import time
from typing import Any

from app import console_audio, session_hardware
from app.actions import limits
from config import config
from robot.audio_devices import query_devices
from robot.camera_devices import camera_devices


def _peak_bytes() -> int:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak if sys.platform == "darwin" else peak * 1024


def sample() -> dict[str, float]:
    return {"cpuSeconds": time.process_time(), "uptimeSeconds": time.monotonic(),
            "peakResidentBytes": float(_peak_bytes())}


def bridge_snapshot(runtime, version: str) -> dict[str, Any]:
    event_seq = runtime.bus.last_seq
    return {
        "version": version, "stage": runtime.stage, "error": runtime.error,
        "bridgeId": runtime.bus.bridge_id, "eventSeq": event_seq,
        "fake": runtime.fake, "offline": runtime.offline, "serial": runtime.serial,
        "hardwareError": runtime.hardware_error, "sessionStarting": runtime._session_launch.pending,
        "audioWaiting": runtime.mac_audio and not runtime.audio_available
        and (runtime.desired is not None or runtime.start_live_on_audio),
        "daemon": {"host": runtime.host, "port": runtime.port,
                   "reachable": runtime.mini is not None and not runtime._motion_failed},
        "limits": limits(), "session": runtime.session.snapshot() if runtime.session is not None else None,
    }


async def telemetry(runtime) -> None:
    while True:
        try:
            await session_hardware.check(runtime)
            await console_audio.follow_music(runtime)
            if runtime.session is not None:
                snap = runtime.session.snapshot()
                runtime.bus.emit("telemetry", **snap, t=time.time(), stage=runtime.stage,
                                 offline=runtime.offline, rssMb=_peak_bytes() // (1024 * 1024))
            await asyncio.sleep(1.0)
        except Exception as exc:  # noqa: BLE001 — 遥测失败不影响主链路
            runtime.bus.emit("error", where="telemetry", message=str(exc))
            await asyncio.sleep(2.0)


def devices(runtime) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    cameras: list[dict[str, str]] = []
    if not runtime.fake:
        try:
            rows = [{"index": i, "name": d["name"], "in": d["max_input_channels"],
                     "out": d["max_output_channels"]}
                    for i, d in enumerate(query_devices())]
        except Exception as exc:  # noqa: BLE001 — 查设备失败只影响列表
            runtime.bus.emit("error", where="devices", message=str(exc))
        try:
            import AVFoundation as AV

            cameras = [{"id": str(device.uniqueID()), "name": str(device.localizedName())}
                       for device in camera_devices(AV)]
        except Exception as exc:  # noqa: BLE001 — enumerate without opening a camera
            runtime.bus.emit("error", where="cameras", message=str(exc))
    return {"audio": rows, "cameras": cameras, "cameraKeywords": config.camera_keywords,
            "audioKeyword": config.audio_device_keyword, "serial": runtime.serial}
