"""Qwen-Audio-Live WebSocket 适配器（实验，仅显式启用）。

URL 的 model 选服务入口，session.model 选前台语音模型。双工由服务端断句。
可选依赖见 requirements-live.txt；本地模式不导入。
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import json
import uuid
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field

import numpy as np
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake

IN_RATE = 16_000
OUT_RATE = 24_000
ENTRY = "qwen-audio-3.1-live"          # URL 查询参数：服务入口
MODEL = "qwen-audio-4.0-realtime-preview"  # 前台语音模型（duplex 要求该模型）
VOICE = "yunshu"                        # 文档默认音色
PLATFORM_HOST = "maas.qianwenaiapi.com"


class LiveError(RuntimeError):
    """连接、配置或服务端 error 事件导致的失败（不做自动重试）。"""


class LiveConnect(connect):
    def process_redirect(self, exc: Exception) -> Exception:
        return exc  # Never forward the API Key to a redirected host.


def _eid() -> str:
    return uuid.uuid4().hex


def resample_24k_to_16k(pcm: bytes) -> bytes:
    """24 kHz → 16 kHz：线性插值，不做抗混叠。"""
    x = np.frombuffer(pcm, dtype="<i2")
    if x.size == 0:
        return b""
    n_out = round(x.size * IN_RATE / OUT_RATE)
    pos = np.arange(n_out) * (OUT_RATE / IN_RATE)
    y = np.interp(pos, np.arange(x.size), x.astype(np.float32))
    return np.clip(np.rint(y), -32768, 32767).astype("<i2").tobytes()


@dataclass
class LiveConfig:
    api_key: str = field(repr=False)
    model: str = MODEL
    voice: str = VOICE
    instructions: str = ""
    modalities: tuple[str, ...] = ("text", "audio")
    host: str = PLATFORM_HOST
    entry: str = ENTRY
    url: str = ""            # 非空则直接使用（测试/私有域名用）
    open_timeout: float = 10.0
    update_timeout: float = 10.0

    def ws_url(self) -> str:
        if self.url:
            return self.url
        return f"wss://{self.host}/api-ws/v1/live?model={self.entry}"

    def session_update(self) -> dict:
        session: dict = {
            "model": self.model,
            "modalities": list(self.modalities),
            "voice": self.voice,
            "turn_detection": {"type": "duplex"},
            "delegation": {"type": "client"},
        }
        if self.instructions:
            session["instructions"] = self.instructions
        return {"type": "session.update", "event_id": _eid(), "session": session}


def event_audio(event: dict) -> bytes:
    """取下行音频负载；非音频事件返回空。"""
    if event.get("type") != "session.output_audio.delta":
        return b""
    try:
        pcm = base64.b64decode(event.get("delta", ""), validate=True)
    except (binascii.Error, ValueError, TypeError) as exc:
        raise LiveError("Invalid audio Base64") from exc
    if len(pcm) % 2:
        raise LiveError("Incomplete PCM16 sample")
    return pcm


class LiveResampler:
    """Keep the 3→2 sample phase across arbitrarily split PCM fragments."""

    def __init__(self):
        self.pending = b""

    def feed(self, pcm: bytes) -> bytes:
        data = self.pending + pcm
        end = len(data) - len(data) % 6
        self.pending = data[end:]
        return resample_24k_to_16k(data[:end])

    def finish(self) -> bytes:
        data, self.pending = self.pending, b""
        return resample_24k_to_16k(data)


@dataclass
class LiveSession:
    """单条连接 = 单个会话；用完必须 close()，服务端按连接时长计费。"""

    config: LiveConfig
    ws: ClientConnection | None = None
    info: dict = field(default_factory=dict)

    async def open(self) -> dict:
        """建连并下发 session.update，等到 session.updated 才返回。"""
        headers = {"Authorization": f"Bearer {self.config.api_key}"}
        try:
            self.ws = await LiveConnect(
                self.config.ws_url(),
                additional_headers=headers,
                open_timeout=self.config.open_timeout, close_timeout=0.5,
            )
        except (OSError, InvalidHandshake) as exc:
            raise LiveError(f"连接失败：{exc}") from exc
        try:
            created = await self._recv_until("session.created")
            self.info = {"session_created": created.get("session", {})}
            await self._send(self.config.session_update())
            updated = await self._recv_until("session.updated")
            self.info["session_updated"] = updated.get("session", {})
            return self.info
        except BaseException:
            await self.close(graceful=False)
            raise

    async def send_audio(self, pcm: bytes) -> None:
        await self._send({
            "type": "session.input_audio.append",
            "audio": base64.b64encode(pcm).decode("ascii"),
        })

    async def events(self) -> AsyncGenerator[dict, None]:
        """逐条产出服务端事件，session.closed 后结束。"""
        assert self.ws is not None, "先 open()"
        async for raw in self.ws:
            event = json.loads(raw)
            kind = event.get("type")
            if kind == "error":
                err = event.get("error", {})
                raise LiveError(f"{err.get('code')}: {err.get('message')}")
            yield event
            if kind == "session.closed":
                return

    async def close(self, graceful: bool = True) -> dict:
        """Normal close captures final usage; failed probes just close the socket."""
        if self.ws is None:
            return {}
        try:
            if graceful:
                async with asyncio.timeout(0.5):
                    await self._send({"type": "session.close", "event_id": _eid()})
                    return await self._recv_until("session.closed")
        except (ConnectionClosed, TimeoutError):
            pass
        finally:
            await self.ws.close()
            self.ws = None
        return {}

    async def _send(self, payload: dict) -> None:
        assert self.ws is not None, "先 open()"
        await self.ws.send(json.dumps(payload, ensure_ascii=False))

    async def _recv_until(self, wanted: str) -> dict:
        assert self.ws is not None, "先 open()"
        deadline = asyncio.get_running_loop().time() + self.config.update_timeout
        while True:
            left = deadline - asyncio.get_running_loop().time()
            if left <= 0:
                raise LiveError(f"等待 {wanted} 超时")
            raw = await asyncio.wait_for(self.ws.recv(), timeout=left)
            event = json.loads(raw)
            kind = event.get("type")
            if kind == wanted:
                return event
            if kind == "error":
                err = event.get("error", {})
                raise LiveError(f"{err.get('code')}: {err.get('message')}")
            if kind == "session.closed":
                raise LiveError(f"会话被关闭，未收到 {wanted}")
