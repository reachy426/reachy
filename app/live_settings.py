"""Reachy voice backend selection and workspace-scoped DashScope settings."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

LIVE_REGIONS = ("cn-beijing", "ap-southeast-1")
LIVE_VOICES = ("yunshu", "xiaoman", "wanfeng", "qingyou", "poxiao", "maiya", "wulong", "xuesong")
LIVE_DEFAULTS = {
    "REACHY_VOICE_BACKEND": "local",
    "QWEN_LIVE_REGION": LIVE_REGIONS[0],
    "QWEN_LIVE_WORKSPACE_ID": "",
    "QWEN_LIVE_VOICE": LIVE_VOICES[0],
    "QWEN_LIVE_INSTRUCTIONS": "",
    "QWEN_LIVE_MAX_SESSION_MINUTES": "15",
}
DEFAULT_INSTRUCTIONS = (
    "你是小瑞，一台陪伴型桌面机器人。用对方的语言回答。先回应对方说的具体内容，不复述问题。"
    "闲聊一两句，语气自然；问原理或细节再展开；只有缺信息时才追问，每次问一个问题。"
    "不要朗读 Markdown，也不要委派任务或声称控制过真实设备。"
)
_WORKSPACE = re.compile(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?")


class LiveConfigurationError(ValueError):
    """Safe to show before opening the microphone or the billable session."""


@dataclass(frozen=True)
class LiveOptions:
    api_key: str = field(repr=False)
    host: str
    voice: str
    instructions: str
    minutes: int


def _setting(key: str) -> str:
    return os.environ.get(key, "").strip() or LIVE_DEFAULTS[key]


def selected_voice_backend() -> str:
    return _setting("REACHY_VOICE_BACKEND")


def live_enabled() -> bool:
    backend = selected_voice_backend()
    if backend not in ("local", "qwen_live"):
        raise LiveConfigurationError("REACHY_VOICE_BACKEND 只接受 local 或 qwen_live")
    return backend == "qwen_live"


def valid_workspace(value: str) -> bool:
    return _WORKSPACE.fullmatch(value) is not None


def live_options() -> LiveOptions:
    key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
    if not key or any(not "!" <= char <= "~" for char in key):
        raise LiveConfigurationError("请在「密钥」中填写同地域的 DASHSCOPE_API_KEY，再重启后端")
    workspace = _setting("QWEN_LIVE_WORKSPACE_ID")
    if not valid_workspace(workspace):
        raise LiveConfigurationError("请填写百炼工作空间 ID（只填 ID，不是 WebSocket 地址）")
    region = _setting("QWEN_LIVE_REGION")
    if region not in LIVE_REGIONS:
        raise LiveConfigurationError("QWEN_LIVE_REGION 只接受 cn-beijing 或 ap-southeast-1")
    voice = _setting("QWEN_LIVE_VOICE")
    if voice not in LIVE_VOICES:
        raise LiveConfigurationError("QWEN_LIVE_VOICE 不是受支持的千问 Live 音色 ID")
    try:
        minutes = int(_setting("QWEN_LIVE_MAX_SESSION_MINUTES"))
    except ValueError:
        minutes = 0
    if not 1 <= minutes <= 60:
        raise LiveConfigurationError("QWEN_LIVE_MAX_SESSION_MINUTES 必须是 1–60 的整数")
    prompt = _setting("QWEN_LIVE_INSTRUCTIONS") or DEFAULT_INSTRUCTIONS
    return LiveOptions(key, f"{workspace}.{region}.maas.aliyuncs.com", voice, prompt, minutes)


def network_offline() -> bool:
    return os.environ.get("REACHY_OFFLINE") == "1"


def require_online_live() -> None:
    if network_offline():
        raise LiveConfigurationError("离线模式不连接千问 Live；请切回 local 或手动关闭离线模式")


def preflight_live() -> None:
    require_online_live()
    live_options()
    try:
        from brain.live import LiveSession as _LiveSession  # noqa: F401 — optional dependency
    except ImportError as exc:
        raise LiveConfigurationError("千问 Live 缺少依赖；请为控制台的 Python 安装 requirements-live.txt") from exc
