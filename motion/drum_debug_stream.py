"""motion/drum_debug_stream.py — 调试台的数据面：判定 CSV 落盘、REST 导出、WS 推送。

主链路只写内存环形缓冲，这里全部跑在 aiohttp 事件循环里，不碰音频线程。
"""
from __future__ import annotations

import asyncio
import json

from aiohttp import web

from motion import drum_debug_bus as debug
from motion.beat_pll import lead_ms
from motion.drum_session_log import DecisionLog

PUSH_HZ = 25.0
FIRE = 0.32
SNAP_MS = 200.0
BANDS = ("sub", "kick_body", "low_tom", "mid_tom", "high_tom", "snare_body",
         "drum_res", "attack_mid", "kick_click", "snare_snap", "metallic", "high_air")
# DRUM_ENGINE=rt 的检测器只有两条激活 + 两条阈值线，轴名随之切换
RT_BANDS = ("O_k", "O_s")
# rt 引擎的调参诊断通道：为什么这一帧没判成
RT_DIAG = ("R_low", "w_dom", "body", "flat", "lvl", "g_kick", "g_click", "g_snap",
           "ARM_k", "ARM_s")
# ADTOF：四类激活 + 各自固定门限，没有门控因子可看
ADTOF_BANDS = ("kick", "snare", "tom", "hat")

DRUMS = ("kick", "snare", "tom", "hat")
KINDS = ("FN", "FP")


def _mode() -> str:
    """生效引擎（adtof 权重缺失时已回退 v2，轴名要跟着走）。"""
    from motion.dsp_factory import engine_name

    return engine_name()


def _rt() -> bool:
    return _mode() == "rt"


def _adtof() -> bool:
    return _mode() == "adtof"


def bands() -> tuple[str, ...]:
    if _adtof():
        return ADTOF_BANDS
    return RT_BANDS if _rt() else BANDS


def diag_axes() -> tuple[str, ...]:
    return RT_DIAG if _rt() else ()


async def _collect(app: web.Application) -> None:
    """0.5s 一轮：把新的自动判定写进当前曲目的 CSV；曲目变了自动换新文件。"""
    log: DecisionLog = app["decisions"]
    while True:
        try:
            events = list(debug.bus.events)
            log.ingest(events)
            log.roll(debug.bus.meta)          # 切歌即时换文件（不等下一条事件）
        except OSError as exc:
            print(f"[DEBUG] 判定 CSV 写入失败：{type(exc).__name__}: {exc}", flush=True)
        await asyncio.sleep(0.5)


async def _decisions(request: web.Request) -> web.Response:
    """当前曲目的判定 CSV（含自动检出与人工标记）。"""
    log: DecisionLog = request.app["decisions"]
    log.ingest(list(debug.bus.events))
    return web.Response(text=log.csv(), headers={
        "Content-Type": "text/csv; charset=utf-8",
        "Content-Disposition": f'attachment; filename="{log.summary()["name"] or "decisions.csv"}"'})


async def _ws(request: web.Request) -> web.WebSocketResponse:
    ws = web.WebSocketResponse(heartbeat=20.0, max_msg_size=4096)
    await ws.prepare(request)
    queue: asyncio.Queue[str] = request.app["ws_queue"]
    await ws.send_str(json.dumps({"hello": {"fire": FIRE, "snap_ms": SNAP_MS,
                                            "bands": bands(), "drums": DRUMS,
                                            "lead_ms": round(lead_ms(), 1),
                                            "diag": diag_axes()}}))
    latest = debug.bus.latest()
    last_t = latest.t if latest else 0.0
    last_event = last_t
    try:
        while not ws.closed:
            frames = debug.bus.since(last_t)
            if frames:
                last_t = frames[-1].t
            events = [item for item in list(debug.bus.events) if item["t"] > last_event]
            if events:
                last_event = max(item["t"] for item in events)
            while not queue.empty():
                await ws.send_str(queue.get_nowait())
            position = debug.bus.position_ms()
            payload = {
                "decisions": request.app["decisions"].summary(),
                "frames": [frame.as_dict(0.0) for frame in frames],
                "events": events,
                "clock": debug.bus.clock(),
                "position_ms": position,
                "meta": debug.bus.meta.as_dict(position),
            }
            await ws.send_str(json.dumps(payload, ensure_ascii=False))
            await asyncio.sleep(1.0 / PUSH_HZ)
    except (asyncio.CancelledError, ConnectionResetError):
        pass
    finally:
        await ws.close()
    return ws

__all__ = ["DRUMS", "FIRE", "KINDS", "SNAP_MS", "bands",
           "diag_axes"]
