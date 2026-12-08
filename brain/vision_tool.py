"""brain/vision_tool.py — 按需 see_camera 云 VLM：默认绝不上传任何画面。

仅当主脑主动调用 `see_camera` 时抓拍 1 帧（长边 ≤768、JPEG80）发给 OpenAI 兼容
Vision 接口；未配 Key / 超时 / 无相机 / VISION_ENABLED=0 时返回固定降级文案。
本地不常驻任何多模态模型，16GB 显存零额外占用。
"""

from __future__ import annotations

import asyncio
import os

import httpx

from config import config
from robot.frame import data_url

UNAVAILABLE = "看不到画面（视觉不可用或未配置）。请说明无法查看，不要编造。"

# 系统级护栏：只许描述客观可见内容，看不清就说看不清
VISION_GUARD = ("你只描述画面里客观可见的东西：物体、颜色、光线、位置。"
                "画面模糊、过暗、被遮挡、或没有明显物体时，直接回答「看不清」「画面较暗」或"
                "「未看清」，不要猜。禁止编造笔记本、便签、文字内容、品牌型号等画面里没有的细节；"
                "没有把握的物体不要列出来。回答不超过两句。")

VISION_PROMPT = ("用户问到你看到了什么、手里拿着什么或桌面上有什么时，可调用 see_camera 抓拍一帧；"
                 "只在确实需要视觉信息时调用，闲聊不要调用。画面只发送这一次，不要描述无关隐私细节。"
                 "只要用户问的是当前画面或手里物品，每次都必须调用 see_camera 重新实时抓拍；"
                 "禁止依据历史对话里「摄像头不可用」「没画面」之类的旧记录直接拒答或沿用旧结论。")
SEE_CAMERA = {"type": "function", "function": {
    "name": "see_camera",
    "description": ("抓拍当前相机画面并回答关于画面的问题。用户每次询问当前画面或手中物品时都要"
                    "重新调用，不要依据历史中「看不到画面/摄像头不可用」的旧结果直接拒答。"),
    "parameters": {"type": "object", "properties": {"question": {"type": "string", "maxLength": 200}},
                   "required": ["question"], "additionalProperties": False},
}}

_TRACKER = None
_MODEL = ""  # 探测成功后缓存，避免每次 see_camera 都打 /v1/models


def _say(message: str) -> None:
    print(f"[VLM] {message}", flush=True)


def attach(tracker) -> None:
    """由 main.py 在 FaceTracker 就绪后注入；未注入时工具视为不可用。"""
    global _TRACKER
    _TRACKER = tracker
    print("[VLM] see_camera 已挂载（按需单帧，非自动上传）" if available() else
          "[VLM] see_camera 未启用（缺 Key/模型或视觉不可用）", flush=True)


def unavailable_reason() -> str:
    if os.getenv("REACHY_OFFLINE") == "1":
        return "离线对话不发送相机画面"
    if not config.vlm_enabled:
        return "VLM_ENABLED=0"
    if not config.vlm_api_key.strip():
        return "缺 VLM_API_KEY（本地服务可填任意非空值）"
    if not config.vlm_base_url.strip():
        return "缺 VLM_BASE_URL"
    if _TRACKER is None:
        return "相机未挂载（main.py 尚未 attach FaceTracker）"
    return ""


def available() -> bool:
    return not unavailable_reason()


def endpoint() -> str:
    base = config.vlm_base_url.rstrip("/")
    return base if base.endswith("/chat/completions") else base + "/chat/completions"


def models_url() -> str:
    root = config.vlm_base_url.rstrip("/")
    root = root.removesuffix("/v1")
    return root + "/v1/models"


async def discover_model(client: httpx.AsyncClient) -> str:
    """VLM_MODEL 留空时问本地服务要已加载模型，避免猜错 ID 触发 400。"""
    try:
        async with asyncio.timeout(3.0):
            response = await client.get(models_url())
        if response.status_code != 200:
            _say(f"自动探测模型失败：GET {models_url()} → HTTP {response.status_code}")
            return ""
        rows = response.json().get("data") or []
        loaded = [r.get("id") for r in rows if isinstance(r, dict) and r.get("loaded")]
        picked = next((i for i in [*loaded, *[r.get("id") for r in rows if isinstance(r, dict)]] if i), "")
        _say(f"自动探测模型：{picked or '(空)'} ← {models_url()}")
        return picked or ""
    except (TimeoutError, httpx.HTTPError, ValueError, TypeError, AttributeError) as exc:
        _say(f"自动探测模型失败：{type(exc).__name__}: {exc}")
        return ""


def _jpeg() -> bytes | None:
    eyes = getattr(_TRACKER, "_eyes", None)
    return eyes.snapshot_jpeg() if eyes is not None else None


async def look(question: str) -> str:
    reason = unavailable_reason()
    if reason:
        _say(f"see_camera 跳过：{reason}")
        return UNAVAILABLE
    jpeg = await asyncio.to_thread(_jpeg)  # 抓帧含 ≤0.6s 等帧，放线程不阻塞事件循环
    if not jpeg:
        _say("see_camera 跳过：没有可用画面")
        return UNAVAILABLE
    prompt = (question or "").strip()[:200] or "简要描述这一帧画面里确实可见的东西。"
    body = {"model": "", "max_tokens": 120, "temperature": 0.2,
            "messages": [{"role": "system", "content": VISION_GUARD},
                         {"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": data_url(jpeg)}},
            ]}]}
    url = endpoint()
    try:
        # trust_env=False：127.0.0.1/localhost 必须绕过系统代理（Clash 等会吞掉本地请求）
        async with asyncio.timeout(config.vlm_timeout), \
                httpx.AsyncClient(trust_env=False) as client:
            model = config.vlm_model.strip() or _MODEL or await discover_model(client)
            globals()["_MODEL"] = model or _MODEL
            if not model:
                _say("没有可用 VLM_MODEL：请设 VLM_MODEL 或确认本地服务 /v1/models 可读")
                return UNAVAILABLE
            body["model"] = model
            _say(f"POST {url} model={model} jpeg={len(jpeg)}B")
            response = await client.post(url, json=body,
                                         headers={"Authorization": f"Bearer {config.vlm_api_key}"})
            if response.status_code in (404, 400):
                globals()["_MODEL"] = ""  # 模型可能被卸载/换掉，下次重新探测
            if response.status_code != 200:
                detail = " ".join(response.text.split())[:200]
                _say(f"HTTP {response.status_code} ← {detail or '(空响应)'}"
                             f"｜model={model}：确认与本地服务加载的一致，或用 /v1/models 自动探测")
                return UNAVAILABLE
            content = response.json()["choices"][0]["message"]["content"]
    except TimeoutError:
        _say(f"超时 {config.vlm_timeout:.1f}s：{url}（本地模型首帧可能较慢，可调大 VLM_TIMEOUT）")
        return UNAVAILABLE
    except httpx.ConnectError as exc:
        globals()["_MODEL"] = ""  # 服务重启后模型列表可能变化
        _say(f"连接失败：{url} ← {type(exc).__name__}: {exc}"
             "｜确认 mlx_vlm.server 已启动且端口一致")
        return UNAVAILABLE
    except httpx.HTTPError as exc:
        _say(f"HTTP 异常：{type(exc).__name__}: {exc}")
        return UNAVAILABLE
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        _say(f"响应解析失败：{type(exc).__name__}: {exc}（期望 choices[0].message.content）")
        return UNAVAILABLE
    text = " ".join(str(content).split())[:300]
    if len(text) < 2:
        _say("服务返回空描述：按看不到处理，不伪造画面")
        return UNAVAILABLE
    _say(f"画面描述：{text[:60]}")
    return text
