"""motion/drum_debug_server.py — 本地调试台（aiohttp，仅 DRUM_DEBUG_UI=1 时启动）。

- `GET /` 调试页面；`WS /ws` 25Hz 推送最新帧 + 增量触发事件 + 元数据 + `mm:ss.s`；
- `GET /api/decisions.csv` 当前曲目的判定 CSV（自动检出 + 人工标记，切歌换新文件）；
- `POST /api/annotate` 人工标记（补元数据、时间码与 ±200ms 特征窗）→ JSONL 追加；
- `GET /api/annotations` 会话列表；`DELETE /api/annotations/{id}` 撤销（写墓碑记录）。
主链路只写内存环形缓冲，序列化、落盘、推送全在 `drum_debug_stream.py` 里，不阻塞音频线程。
"""
from __future__ import annotations

import asyncio
import json
import time
import uuid
from pathlib import Path

from aiohttp import web

from config import config
from motion import drum_debug_bus as debug
from motion.drum_debug_stream import (  # 数据面：判定 CSV / REST 导出 / WS 推送
    DRUMS,
    FIRE,
    KINDS,
    SNAP_MS,
    _collect,
    _decisions,
    _ws,
    bands,
    diag_axes,
)
from motion.drum_session_log import DecisionLog

HERE = Path(__file__).resolve().parent
PAGE = HERE / "drum_debug.html"
LOG_PATH = Path(__file__).resolve().parent.parent / "logs" / "drum_annotations.jsonl"


def _append(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fd:
        fd.write(json.dumps(record, ensure_ascii=False) + "\n")
    path.chmod(0o600)


class Session:
    """本会话标注：内存列表供撤销，JSONL 只追加（撤销写墓碑，不改旧行）。"""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or LOG_PATH
        self.items: list[dict] = []

    def add(self, kind: str, drum: str, at: float, note: str = "") -> dict:
        debug.bus.calibrate_now()
        position = debug.bus.position_ms()
        record = {
            "id": uuid.uuid4().hex[:12],
            "kind": kind,
            "drum": drum,
            "clock": debug.bus.clock(),
            "position_ms": position,
            "meta": debug.bus.meta.as_dict(position),
            "frames": [frame.as_dict(at) for frame in debug.bus.window(at, SNAP_MS)],
            "created": round(time.time(), 3),
            "note": note,
        }
        self.items.append(record)
        return record

    def flush(self, record: dict) -> None:
        """阻塞落盘，调用方用 to_thread 包一层。"""
        _append(self.path, record)

    def drop(self, ident: str) -> bool:
        for record in self.items:
            if record["id"] == ident:
                self.items.remove(record)
                return True
        return False


def _event(record: dict) -> str:
    return json.dumps({"event": "annotation", "item": record}, ensure_ascii=False)


async def _page(_: web.Request) -> web.StreamResponse:
    if not PAGE.exists():
        raise web.HTTPNotFound(text="drum_debug.html 缺失")
    return web.FileResponse(PAGE, headers={"Cache-Control": "no-store"})


async def _list(request: web.Request) -> web.Response:
    session: Session = request.app["session"]
    return web.json_response({"items": session.items, "log": str(session.path)})


async def _annotate(request: web.Request) -> web.Response:
    session: Session = request.app["session"]
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise web.HTTPBadRequest(text="body 非 JSON")
    kind = str(body.get("kind", "")).strip().upper()
    drum = str(body.get("drum", "")).strip().lower()
    if kind not in KINDS or drum not in DRUMS:
        raise web.HTTPBadRequest(text="kind/drum 非法")
    try:
        at = float(body.get("t"))
    except (TypeError, ValueError):
        raise web.HTTPBadRequest(text="t 非法")
    record = session.add(kind, drum, at, str(body.get("note", ""))[:200])
    await asyncio.to_thread(session.flush, record)
    await asyncio.to_thread(request.app["decisions"].annotate, record)
    if (queue := request.app.get("ws_queue")) is not None:
        queue.put_nowait(_event(record))
    return web.json_response(record)


async def _undo(request: web.Request) -> web.Response:
    session: Session = request.app["session"]
    ident = request.match_info["ident"]
    removed = session.drop(ident)
    await asyncio.to_thread(session.flush, {"id": ident, "kind": "UNDO",
                                           "created": round(time.time(), 3)})
    return web.json_response({"removed": removed, "id": ident})


async def _lead(request: web.Request) -> web.Response:
    """头部提前量实时校准：看着 Reachy 磕头拧到严丝合缝，无需重启。"""
    from motion.beat_pll import LEAD_RANGE, lead_ms, set_lead_ms

    value: float | None = None
    if request.can_read_body:
        try:
            body = await request.json()
            value = float(body.get("ms"))
        except (ValueError, TypeError, UnicodeDecodeError):
            raise web.HTTPBadRequest(text="body 需为 {\"ms\": 数值}")
    elif "ms" in request.query:
        try:
            value = float(request.query["ms"])
        except ValueError:
            raise web.HTTPBadRequest(text="ms 非法")
    if value is None:
        return web.json_response({"lead_ms": round(lead_ms(), 1),
                                  "range": list(LEAD_RANGE)})
    applied = set_lead_ms(value)
    return web.json_response({"lead_ms": round(applied, 1), "range": list(LEAD_RANGE)})


def make_app() -> web.Application:
    app = web.Application()
    app["session"] = Session()
    app["decisions"] = DecisionLog()
    app["ws_queue"] = asyncio.Queue(maxsize=64)
    app.add_routes([web.get("/", _page), web.get("/ws", _ws),
                    web.get("/api/annotations", _list),
                    web.get("/api/decisions.csv", _decisions),
                    web.post("/api/annotate", _annotate),
                    web.get("/api/lead", _lead), web.post("/api/lead", _lead),
                    web.delete("/api/annotations/{ident}", _undo)])
    return app


async def _serve(port: int) -> None:
    app = make_app()
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", port)
    await site.start()
    collector = asyncio.create_task(_collect(app))
    print(f"[DEBUG] 频谱标注台 http://127.0.0.1:{port}/ "
          f"（判定 CSV → {app['decisions'].folder}）", flush=True)
    try:
        await asyncio.Event().wait()
    finally:
        collector.cancel()
        await app["decisions"].roll(debug.bus.meta)
        await runner.cleanup()


def serve(port: int | None = None) -> asyncio.Task[None]:
    """在当前事件循环里起服务；返回任务，调用方负责 cancel。"""
    return asyncio.create_task(_serve(port or config.drum_debug_port))


__all__ = ["FIRE", "LOG_PATH", "Session", "bands", "diag_axes", "make_app", "serve"]
