"""Read-only cumulative bridge counters; sampled only by the monitor client."""

import asyncio
import resource
import sys
import time
from typing import Any

from app.actions import limits
from config import config


def _peak_bytes() -> int:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak if sys.platform == "darwin" else peak * 1024


def sample() -> dict[str, float]:
    return {"cpuSeconds": time.process_time(), "uptimeSeconds": time.monotonic(),
            "peakResidentBytes": float(_peak_bytes())}


def bridge_snapshot(runtime, version: str) -> dict[str, Any]:
    return {
        "version": version, "stage": runtime.stage, "error": runtime.error,
        "fake": runtime.fake, "offline": runtime.offline, "serial": runtime.serial,
        "daemon": {"host": runtime.host, "port": runtime.port, "reachable": runtime.mini is not None},
        "limits": limits(), "session": runtime.session.snapshot() if runtime.session is not None else None,
    }


async def telemetry(runtime) -> None:
    while True:
        try:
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
    if not runtime.fake:
        try:
            import sounddevice as sd

            rows = [{"index": i, "name": d["name"], "in": d["max_input_channels"],
                     "out": d["max_output_channels"]}
                    for i, d in enumerate(sd.query_devices())]
        except Exception as exc:  # noqa: BLE001 — 查设备失败只影响列表
            runtime.bus.emit("error", where="devices", message=str(exc))
    return {"audio": rows, "cameraKeywords": config.camera_keywords,
            "audioKeyword": config.audio_device_keyword, "serial": runtime.serial}
