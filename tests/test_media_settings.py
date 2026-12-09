import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from app.frame_grab import GrabError, grab
from app.media_settings import (
    CAMERA_DEVICE,
    CAMERA_ENABLED,
    MIC_DEVICE,
    MIC_ENABLED,
    OUTPUT_DEVICE,
)
from robot.audio import DuplexAudio
from robot.audio_devices import system_devices
from robot.camera_devices import pick_camera


def test_camera_uses_explicit_uid_and_does_not_fall_back(monkeypatch):
    def device(uid):
        return SimpleNamespace(uniqueID=lambda: uid, localizedName=lambda: "Same name")

    first, second = device("one"), device("two")
    av = SimpleNamespace(AVMediaTypeVideo="video", AVCaptureDevice=SimpleNamespace(
        devicesWithMediaType_=lambda _: [first, second]))
    monkeypatch.setenv(CAMERA_DEVICE, "two")
    assert pick_camera(av, [], 0) is second
    monkeypatch.setenv(CAMERA_DEVICE, "missing")
    assert pick_camera(av, [], 0) is None
    monkeypatch.setenv(CAMERA_ENABLED, "0")
    with pytest.raises(GrabError, match="摄像头已关闭"):
        grab([], 0)


def test_audio_routes_select_direction_and_ignore_disabled_mic(monkeypatch):
    devices = [{"name": name, "max_input_channels": mic, "max_output_channels": out}
               for name, mic, out in [("USB", 0, 1), ("USB", 1, 0), ("Built-in", 0, 2)]]
    sd = SimpleNamespace(_terminate=Mock(), _initialize=Mock(), query_devices=lambda: devices,
                         default=SimpleNamespace(device=(1, 2)))
    monkeypatch.setattr("robot.audio_devices.sd", sd)
    monkeypatch.setenv(MIC_ENABLED, "1")
    monkeypatch.setenv(MIC_DEVICE, "USB")
    monkeypatch.setenv(OUTPUT_DEVICE, "USB")
    assert system_devices() == (1, 0)
    monkeypatch.setenv(MIC_DEVICE, "missing")
    with pytest.raises(RuntimeError, match="missing"):
        system_devices()
    monkeypatch.setenv(MIC_ENABLED, "0")
    assert system_devices() == (-1, 0)


def test_disabled_mic_opens_only_output_and_preserves_volume(monkeypatch):
    duplex_stream, output_stream = Mock(), Mock()
    monkeypatch.setattr("robot.audio.sd.Stream", duplex_stream)
    monkeypatch.setattr("robot.audio.sd.OutputStream", output_stream)
    monkeypatch.setenv(MIC_ENABLED, "0")
    monkeypatch.setenv("REACHY_OUTPUT_VOLUME", "50")

    async def run():
        audio = DuplexAudio((-1, 3))
        audio.start()
        duplex_stream.assert_not_called()
        assert output_stream.call_args.kwargs["device"] == 3
        await audio.write(np.full(4, 0.5, dtype=np.float32))
        out = np.empty((4, 1), dtype=np.float32)
        output_stream.call_args.kwargs["callback"](out, 4, None, None)
        np.testing.assert_array_equal(out[:, 0], [0.25] * 4)
        assert await audio.read(timeout=0) is None
        audio.stop()
        output_stream.return_value.close.assert_called_once()

    asyncio.run(run())
