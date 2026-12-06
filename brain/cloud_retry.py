"""brain/cloud_retry.py — 区分瞬时断连与真故障，给出退避时长。

DeepSeek 侧偶发 `RemoteProtocolError` / `Server disconnected` / 连接重置时，
立刻进入 300s 冷却会让机器人断一次连就哑火五分钟。这里把这类错误单独识别，
按 1.5s 起、8s 封顶的指数退避，允许下一轮（或本轮）自动重试；只有确定的
服务级失败（鉴权、SSE 解析、空回复）才用原来的长冷却。
"""
from __future__ import annotations

import httpx

# 只要"连接被对端掐断"这一类；超时（首 token 慢）不重试，直接走本地，免得拖两倍延迟
TRANSIENT = (
    httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError,
    httpx.ConnectError, httpx.ConnectTimeout, ConnectionResetError, BrokenPipeError,
)
_MARKERS = ("server disconnected", "remoteprotocol", "connection reset",
            "connection aborted", "incomplete chunked", "peer closed")


def is_transient(exc: BaseException) -> bool:
    """瞬时断连判定：类型命中，或消息里出现底层断连特征。"""
    if isinstance(exc, TRANSIENT):
        return True
    text = f"{type(exc).__name__} {exc}".lower()
    return any(marker in text for marker in _MARKERS)


def retry_delay(exc: BaseException, failures: int, settings) -> float:
    """瞬时断连 → 短退避（1.5s 起，8s 封顶）；其余沿用长冷却。"""
    if not is_transient(exc):
        base = max(0.0, settings.cloud_retry_after)
        return max(base, settings.cloud_recover_after) if failures >= 3 else base
    base = max(0.05, settings.cloud_transient_backoff)
    cap = max(base, settings.cloud_transient_max)
    return min(cap, base * (2 ** max(0, failures - 1)))
