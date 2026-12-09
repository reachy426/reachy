"""robot/audio.py — 全双工音频：单一 sd.Stream 同回调采集+播放。

通过 sounddevice 直接访问 CoreAudio（配合 no_media 连接，绕过 SDK 媒体系统）。
单个 duplex 流同时持有麦克风与机载扬声器，根治双流抢占 UAC 硬件的 err=-10863。
采样率统一 16kHz、单声道、float32，与 webrtcvad / faster-whisper / say 对齐。
"""

from __future__ import annotations

import asyncio
import queue
import threading
from collections.abc import Callable
from contextlib import suppress

import numpy as np
import sounddevice as sd

from app.media_settings import MIC_ENABLED, enabled
from config import config, output_volume
from robot.audio_devices import reachy_device

SAMPLE_RATE = 16000        # 采样率（麦克风与 TTS 统一）
FRAME_SAMPLES = 480        # 30ms（webrtcvad 帧长）
CHUNK_SAMPLES = 1600       # 100ms 播放块

def rms(x: np.ndarray) -> float:
    """音频帧的均方根幅度（用于说话微动包络）。"""
    if x.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(x.astype(np.float32) ** 2)))


class DuplexAudio:
    """单一全双工 sd.Stream：一个设备句柄、一个回调，同时采集与播放。"""

    def __init__(self, device: int | tuple[int | None, int | None] | None = None, gain: float = 2.0) -> None:
        device = device if device is not None else reachy_device()
        if device is None:
            raise RuntimeError(f"未找到全双工设备：{config.audio_device_keyword}")
        self.capture_enabled = enabled(MIC_ENABLED)
        mic, speaker = device if isinstance(device, tuple) else (device, device)
        if speaker is None or speaker < 0 or (self.capture_enabled and (mic is None or mic < 0)):
            raise RuntimeError("Mac 需要可用的音频设备")
        self.device = (mic, speaker)
        self.gain = gain
        self.output_volume = output_volume()
        self.muted = False
        self._output_current = self.output_volume
        self._loop = asyncio.get_running_loop()
        self._mic: asyncio.Queue[np.ndarray] = asyncio.Queue(maxsize=64)
        self._spk: queue.Queue[tuple[np.ndarray, Callable[[], None] | None]] = queue.Queue(maxsize=24)
        self._partial = np.zeros(0, dtype=np.float32)
        self._lock = threading.Lock()
        self._stream: sd.Stream | sd.OutputStream | None = None
        self._playing = False
        self._silent_frames = 0
        self.underruns = 0          # 播放期间缓冲耗尽（输出静音）的次数
        self._read_spk_underrun = False
        self.fx = None              # RobotVoiceFX：装了就在写盘前逐块调制（跨块有状态）

    @property
    def is_playing(self) -> bool:
        """当前回调是否正在输出非静音样本（带滞后，避免块间静音闪断误切换 VAD 门限）。"""
        return self._playing

    def _on_audio(self, indata, outdata, frames, time_info, status) -> None:
        chunk = np.clip(indata[:, 0] * self.gain, -1.0, 1.0)  # 取 ch0 + 软件增益限幅
        self._loop.call_soon_threadsafe(self._put_mic, chunk)
        self._on_output(outdata, frames, time_info, status)

    def _on_output(self, outdata, frames, time_info, status) -> None:
        was_playing = self._playing
        starts: list[Callable[[], None]] = []
        out = self._read_spk(frames, starts)
        volume = self.output_volume
        if self.muted:  # Consume PCM and its caption markers even with the speaker muted.
            out.fill(0)
            self._output_current = 0.0
        elif volume != self._output_current:
            out *= volume if frames == 1 else np.linspace(self._output_current, volume, frames, dtype=np.float32)
            self._output_current = volume
        elif volume != 1:
            out *= volume
        outdata[:, 0] = out
        for start in starts:
            self._loop.call_soon_threadsafe(start)
        if was_playing and self._read_spk_underrun:
            self.underruns += 1
        # 实际播放状态逐帧更新：有声即置位，连续 5 帧(150ms)静音才撤下
        if float(np.sqrt(np.mean(out * out))) > 1e-4:
            self._playing = True
            self._silent_frames = 0
        else:
            self._silent_frames += 1
            if self._silent_frames >= 5:
                self._playing = False

    def _put_mic(self, chunk: np.ndarray) -> None:
        try:
            self._mic.put_nowait(chunk)
        except asyncio.QueueFull:
            pass  # 队列满则丢弃积压帧，保证实时性

    def _read_spk(self, n: int, starts: list[Callable[[], None]]) -> np.ndarray:
        out = np.empty(n, dtype=np.float32)
        filled = 0
        with self._lock:
            if self._partial.size:
                take = min(n, self._partial.size)
                out[:take] = self._partial[:take]
                self._partial = self._partial[take:]
                filled = take
            while filled < n:
                try:
                    chunk, on_first_pcm = self._spk.get_nowait()
                except queue.Empty:
                    break
                if on_first_pcm is not None:
                    starts.append(on_first_pcm)
                take = min(n - filled, chunk.size)
                out[filled:filled + take] = chunk[:take]
                filled += take
                if take < chunk.size:
                    self._partial = chunk[take:]
                    break
        if filled < n:
            out[filled:] = 0.0
        self._read_spk_underrun = filled < n
        return out

    def start(self) -> None:
        options = {"samplerate": SAMPLE_RATE, "dtype": "float32", "blocksize": FRAME_SAMPLES, "latency": "low"}
        if self.capture_enabled:
            self._stream = sd.Stream(device=self.device, channels=(1, 1), callback=self._on_audio, **options)
        else:
            self._stream = sd.OutputStream(device=self.device[1], channels=1, callback=self._on_output, **options)
        self._stream.start()

    def drain(self) -> None:
        """清空采集队列积压旧帧（进入播放前调用，避免旧语音误判打断）。"""
        while True:
            try:
                self._mic.get_nowait()
            except asyncio.QueueEmpty:
                break

    def clear_spk(self) -> None:
        """清空播放队列与残留（打断时立即静音）。"""
        with self._lock:
            while True:
                try:
                    self._spk.get_nowait()
                except queue.Empty:
                    break
            self._partial = np.zeros(0, dtype=np.float32)

    async def read(self, timeout: float | None = None) -> np.ndarray | None:
        """取一帧；带 timeout 超时返回 None，无限等待则阻塞至有帧。"""
        try:
            if timeout is None:
                return await self._mic.get()
            return await asyncio.wait_for(self._mic.get(), timeout)
        except TimeoutError:
            return None

    async def write(self, chunk: np.ndarray) -> None:
        """把播放样本送入播放队列（供回调消费），非阻塞。"""
        await self.write_marked(chunk, None)

    async def write_marked(self, chunk: np.ndarray, on_first_pcm: Callable[[], None] | None) -> None:
        if not chunk.size:
            return
        if self.fx is not None:     # 说话微动包络取自调制前的原始 PCM，不受 fx 影响
            chunk = self.fx.process(chunk)
        await self._enqueue(chunk.astype(np.float32, copy=False), on_first_pcm)

    async def write_boundary(self, callback: Callable[[], None]) -> None:
        """零帧标记：回调消费前面的采样后才触发，不插入静音。"""
        await self._enqueue(np.empty(0, dtype=np.float32), callback)

    async def _enqueue(self, chunk: np.ndarray, callback: Callable[[], None] | None) -> None:
        item = (chunk, callback)
        while True:
            try:
                self._spk.put_nowait(item)
                return
            except queue.Full:
                # A cancelled turn must not enqueue stale PCM after clear_spk().
                await asyncio.sleep(0.005)

    def stop(self) -> None:
        if (stream := self._stream) is not None:
            self._stream = None
            with suppress(sd.PortAudioError):
                stream.stop()
            stream.close()
