"""brain/vision_tool.py — 按需 see_camera 云 VLM：默认绝不上传任何画面。

仅当主脑主动调用 `see_camera` 时抓拍 1 帧（长边 ≤768、JPEG80）发给 OpenAI 兼容
Vision 接口；未配 Key / 超时 / 无相机 / VISION_ENABLED=0 时返回固定降级文案。
本地不常驻任何多模态模型，16GB 显存零额外占用。
"""

from __future__ import annotations

import asyncio
import logging

import httpx

from config import config
from robot.eyes import data_url

_LOG = logging.getLogger(__name__)
UNAVAILABLE = "看不到画面（视觉不可用或未配置）。请说明无法查看，不要编造。"

VISION_PROMPT = ("用户问到你看到了什么、手里拿着什么或桌面上有什么时，可调用 see_camera 抓拍一帧；"
                 "只在确实需要视觉信息时调用，闲聊不要调用。画面只发送这一次，不要描述无关隐私细节。")
SEE_CAMERA = {"type": "function", "function": {
    "name": "see_camera", "description": "抓拍当前相机画面并回答关于画面的问题。",
    "parameters": {"type": "object", "properties": {"question": {"type": "string", "maxLength": 200}},
                   "required": ["question"], "additionalProperties": False},
}}

_TRACKER = None


def attach(tracker) -> None:
    """由 main.py 在 FaceTracker 就绪后注入；未注入时工具视为不可用。"""
    global _TRACKER
    _TRACKER = tracker
    print("[VLM] see_camera 已挂载（按需单帧，非自动上传）" if available() else
          "[VLM] see_camera 未启用（缺 Key/模型或视觉不可用）", flush=True)


def available() -> bool:
    return bool(config.vlm_enabled and config.vlm_api_key.strip() and config.vlm_model.strip()
                and config.vlm_base_url.strip() and _TRACKER is not None)


def _jpeg() -> bytes | None:
    eyes = getattr(_TRACKER, "_eyes", None)
    return eyes.snapshot_jpeg() if eyes is not None else None


async def look(question: str) -> str:
    if not available():
        return UNAVAILABLE
    jpeg = _jpeg()
    if not jpeg:
        return UNAVAILABLE
    prompt = (question or "").strip()[:200] or "简要描述这一帧画面。"
    body = {"model": config.vlm_model, "max_tokens": 120, "temperature": 0.2,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": data_url(jpeg)}},
            ]}]}
    url = config.vlm_base_url.rstrip("/") + "/chat/completions"
    try:
        async with asyncio.timeout(config.vlm_timeout), httpx.AsyncClient() as client:
            response = await client.post(url, json=body,
                                         headers={"Authorization": f"Bearer {config.vlm_api_key}"})
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
    except (TimeoutError, httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
        _LOG.warning("VLM 不可用(%s)；降级为无法查看画面", type(exc).__name__)
        return UNAVAILABLE
    text = " ".join(str(content).split())[:300]
    return text or UNAVAILABLE
