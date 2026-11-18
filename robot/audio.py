"""robot/audio.py — 麦克风采集、扬声器播放与音频工具。

通过 sounddevice 直接访问 CoreAudio（配合 no_media 连接，绕过 SDK 媒体系统）。
采样率统一 16kHz、单声道、float32，与 webrtcvad / faster-whisper / edge-tts 对齐。
"""

from __future__ import annotations

import asyncio
from typing import Optional

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16000        # 采样率（麦克风与 TTS 统一）
FRAME_SAMPLES = 480        # 30ms（webrtcvad 帧长）
CHUNK_SAMPLES = 1600       # 100ms 播放块

MIC_DEVICE_NAME = "Reachy Mini Audio"
SPEAKER_DEVICE_NAME = "Reachy Mini Audio"   # 机载扬声器（与麦克风同一 UAC 设备，2ch@16kHz）


def _find_device(name: str, *, is_input: bool) -> Optional[int]:
    """按子串匹配设备名，返回 sounddevice 设备索引（无则 None）。"""
    key = "max_input_channels" if is_input else "max_output_channels"
    for idx, dev in enumerate(sd.query_devices()):
        if name in dev["name"] and dev[key] > 0:
            return idx
    return None


def _resolve_speaker() -> Optional[int]:
    """锁定机载扬声器：精确匹配 Reachy Mini Audio 且 max_output_channels > 0；绝不回落到默认输出(显示器/Mac)。"""
    for idx, dev in enumerate(sd.query_devices()):
        if dev["name"] == SPEAKER_DEVICE_NAME and dev["max_output_channels"] > 0:
            return idx
    return None


def rms(x: np.ndarray) -> float:
    """音频帧的均方根幅度（用于说话微动包络）。"""
    if x.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(x.astype(np.float32) ** 2)))


class Microphone:
    """后台采集线程 → asyncio.Queue（30ms 帧，非阻塞取帧）。"""

    def __init__(self, device: Optional[int] = None, gain: float = 2.0, canceller=None) -> None:
        self.device = device if device is not None else _find_device(MIC_DEVICE_NAME, is_input=True)
        if self.device is None:
            raise RuntimeError(f"未找到麦克风设备：{MIC_DEVICE_NAME}")
        self.gain = gain
        self.canceller = canceller  # 回声消除器（可选，全双工）
        self._loop = asyncio.get_running_loop()
        self._queue: asyncio.Queue[np.ndarray] = asyncio.Queue(maxsize=64)
        self._stream: Optional[sd.InputStream] = None

    def start(self) -> None:
        self._stream = sd.InputStream(
            device=self.device, channels=1, samplerate=SAMPLE_RATE,
            dtype="float32", blocksize=FRAME_SAMPLES, latency="low", callback=self._on_audio,
        )
        self._stream.start()

    def _on_audio(self, indata, frames, time_info, status) -> None:
        # 单声道取 ch0：实测该设备 ch0==ch1（单声道信号复制到两路），取单路避免相位抵消。
        chunk = indata[:, 0]
        if self.canceller is not None:
            chunk = self.canceller.cancel(chunk)  # 全双工：减去机器人自己播音的回声
        if self.gain != 1.0:
            chunk = np.clip(chunk * self.gain, -1.0, 1.0)  # 软件增益，限幅防削波
        self._loop.call_soon_threadsafe(self._put, chunk.copy())

    def _put(self, chunk: np.ndarray) -> None:
        try:
            self._queue.put_nowait(chunk)
        except asyncio.QueueFull:
            pass  # 队列满则丢弃积压帧，保证实时性

    def drain(self) -> None:
        """清空队列中积压的旧帧（进入播放前调用，避免旧语音误判打断）。"""
        while True:
            try:
                self._queue.get_nowait()
            except asyncio.QueueEmpty:
                break

    async def read(self, timeout: Optional[float] = None) -> Optional[np.ndarray]:
        """取一帧；带 timeout 超时返回 None，无限等待则阻塞至有帧。"""
        try:
            if timeout is None:
                return await self._queue.get()
            return await asyncio.wait_for(self._queue.get(), timeout)
        except asyncio.TimeoutError:
            return None

    def read_nowait(self) -> np.ndarray:
        """非阻塞取一帧；队列空抛 asyncio.QueueEmpty。"""
        return self._queue.get_nowait()

    def stop(self) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None


class Speaker:
    """扬声器播放（阻塞 write，供 asyncio.to_thread 调用）。"""

    def __init__(self, device: Optional[int] = None, canceller=None) -> None:
        self.device = device if device is not None else _resolve_speaker()
        if self.device is None:
            raise RuntimeError(f"未找到扬声器设备：{SPEAKER_DEVICE_NAME}")
        self.device_name = sd.query_devices(self.device)["name"]
        self.canceller = canceller  # 回声消除参考信号（可选）
        self._stream: Optional[sd.OutputStream] = None

    def start(self) -> None:
        if self._stream is not None:
            return
        self._stream = sd.OutputStream(
            device=self.device, channels=1, samplerate=SAMPLE_RATE, dtype="float32", latency="low",
        )
        self._stream.start()

    def write(self, chunk: np.ndarray) -> None:
        if self._stream is not None and chunk.size:
            if self.canceller is not None:
                self.canceller.feed(chunk)  # 喂入播音参考，供回声消除
            self._stream.write(chunk.astype(np.float32, copy=False))

    def stop(self) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
