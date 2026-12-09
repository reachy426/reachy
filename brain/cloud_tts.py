"""Fish Audio raw PCM and Seed 3.0 JSONL → mono 16 kHz float32."""

from __future__ import annotations

import base64
import json
import os
from collections.abc import AsyncGenerator
from contextlib import aclosing
from urllib.parse import quote
from uuid import uuid4

import httpx
import numpy as np

from brain.tts import FISH_MODELS, SEED_TTS, TTSServiceError
from robot.audio import CHUNK_SAMPLES, SAMPLE_RATE

_FISH_URL = "https://api.fish.audio/v1/tts"
_SEED_DONE = "TTS_STREAM_FINAL_REASON_CLOSED"


class CloudTTS:
    def __init__(self, model: str, key: str, voice: str) -> None:
        if model not in (*FISH_MODELS, SEED_TTS):
            raise ValueError("Unsupported cloud TTS model")
        self.engine, self._key, self._voice = model, key, voice
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(20, connect=5), follow_redirects=False)

    async def close(self) -> None:
        await self._client.aclose()

    async def stream(self, text: str) -> AsyncGenerator[np.ndarray, None]:
        if not text.strip():
            return
        self._check_online()
        carry = b""
        has_audio = False
        try:
            async with aclosing(self._audio(text)) as packets:
                async for packet in packets:
                    self._check_online()
                    data = carry + packet
                    end = len(data) & ~1
                    carry = data[end:]
                    for start in range(0, end, CHUNK_SAMPLES * 2):
                        block = data[start:min(start + CHUNK_SAMPLES * 2, end)]
                        has_audio = True
                        yield np.frombuffer(block, dtype="<i2").astype(np.float32) / 32768
        except httpx.HTTPError:
            # Do not log raw provider errors, request headers, or text.
            raise TTSServiceError(f"{self.engine} 网络连接中断或超时；请检查网络后重试") from None
        if carry or not has_audio:
            raise TTSServiceError(f"{self.engine} 返回了空音频或不完整的 PCM")

    def _check_online(self) -> None:
        if os.environ.get("REACHY_OFFLINE") == "1":
            raise TTSServiceError("离线模式不会发送朗读文本；请改用本地 Qwen3-TTS 或关闭离线模式")

    async def _audio(self, text: str) -> AsyncGenerator[bytes, None]:
        fish = self.engine in FISH_MODELS
        if fish:
            url = _FISH_URL
            headers = {"Authorization": f"Bearer {self._key}", "model": self.engine}
            body = {"text": text, "reference_id": self._voice, "format": "pcm", "sample_rate": SAMPLE_RATE}
        else:
            voice = quote(self._voice, safe="")
            url = f"https://voice.cn-beijing.volces.com/api/v3/text-to-speech/{voice}/streaming"
            headers = {"X-Api-Key": self._key, "X-Request-Id": str(uuid4())}
            body = {"text": text, "model_id": "doubao-seed-tts-3.0",
                    "output_format": {"format": "pcm", "sample_rate": SAMPLE_RATE}}
        async with self._client.stream("POST", url, headers=headers, json=body) as response:
            self._check_status(response.status_code)
            if fish:
                content_type = response.headers.get("Content-Type", "").partition(";")[0].strip().lower()
                if content_type.startswith("text/") or "json" in content_type or content_type in {"audio/mpeg", "audio/wav", "audio/ogg"}:
                    raise TTSServiceError(f"{self.engine} 未返回 PCM 音频")
                async for data in response.aiter_bytes():
                    yield data
            else:
                async with aclosing(self._seed_audio(response)) as packets:
                    async for data in packets:
                        yield data

    def _check_status(self, code: int) -> None:
        if code == 200:
            return
        reason = {401: "请检查 API Key", 402: "余额或模型用量不足", 403: "请检查 API Key 和模型／音色权限",
                  404: "请检查音色 ID 和模型权限", 429: "达到调用限制；请稍后手动重试"}.get(code)
        raise TTSServiceError(f"{self.engine} HTTP {code}：{reason or '合成请求失败'}")

    async def _seed_audio(self, response: httpx.Response) -> AsyncGenerator[bytes, None]:
        async for line in response.aiter_lines():
            if not line.strip():
                continue
            try:
                event = json.loads(line)
                match event["event"]:
                    case "audio":
                        yield base64.b64decode(event["audio"], validate=True)
                    case "final" if event.get("reason") == _SEED_DONE:
                        return
                    case "error" | "final":
                        raise TTSServiceError("Seed TTS 3.0 合成失败；请检查音色权限及服务额度")
            except (ValueError, TypeError, KeyError):
                raise TTSServiceError("Seed TTS 3.0 响应格式无效") from None
        raise TTSServiceError("Seed TTS 3.0 音频流提前结束")
