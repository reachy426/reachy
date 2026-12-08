"""app/bridge.py — 本地控制台后端：FastAPI + WebSocket 事件流。

启动：`python -u -m app.bridge --handshake /tmp/handshake.json [--fake-mini]`。
只绑 127.0.0.1，端口随机，令牌写 0600 握手文件；Swift App 读文件后带 Bearer 连接。
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import contextlib
import json
import os
import secrets
import socket
import sys
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Annotated, Any

from fastapi import (
    Body,
    Depends,
    FastAPI,
    Header,
    HTTPException,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import JSONResponse

from app import catalog
from app.actions import ActionError, apply_pose, sanitize_pose, validate_move
from app.events import EventBus, StdoutTee
from app.labs import LabRunner
from app.settings_store import patch
from app.state import VERSION, BridgeRuntime

TOKEN = secrets.token_urlsafe(24)
Payload = Annotated[dict[str, Any], Body()]


class ApiError(Exception):
    def __init__(self, message: str, code: str = "bad_request", status: int = 400) -> None:
        super().__init__(message)
        self.message, self.code, self.status = message, code, status


def create_app(*, fake: bool = False, serial: str = "auto",
               auto_connect: bool = True) -> FastAPI:
    bus = EventBus()
    runtime = BridgeRuntime(bus, serial=serial, fake=fake)
    labs = LabRunner(bus)

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        bus.bind_loop(asyncio.get_running_loop())
        if auto_connect:
            asyncio.create_task(runtime.connect())
        try:
            yield
        finally:
            await labs.stop_all()
            await runtime.stop_session()

    app = FastAPI(title="Reachy Console Bridge", version=VERSION, lifespan=lifespan)
    app.state.bus, app.state.runtime, app.state.labs = bus, runtime, labs

    def auth(authorization: str = Header(default="")) -> None:
        if authorization.removeprefix("Bearer ").strip() != TOKEN:
            raise HTTPException(status_code=401, detail="bad token")

    guard = [Depends(auth)]

    @app.exception_handler(ApiError)
    async def _api_error(_request, exc: ApiError) -> JSONResponse:
        return JSONResponse(status_code=exc.status,
                            content={"code": exc.code, "message": exc.message})

    @app.exception_handler(ActionError)
    async def _action_error(_request, exc: ActionError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"code": "action", "message": str(exc)})

    @app.get("/api/health", dependencies=guard)
    async def health() -> dict[str, Any]:
        return {"version": VERSION, "pid": os.getpid(), "fake": fake,
                "root": str(Path.cwd()), "python": sys.executable,
                "daemon": runtime.daemon.status() is not None or fake}

    @app.get("/api/state", dependencies=guard)
    async def state() -> dict[str, Any]:
        return runtime.snapshot()

    @app.post("/api/session/connect", dependencies=guard)
    async def connect() -> dict[str, Any]:
        return await runtime.connect()

    @app.post("/api/session/start", dependencies=guard)
    async def start(payload: Payload | None = None) -> dict[str, Any]:
        payload = payload or {}
        mode = str(payload.get("mode", "voice"))
        if mode not in ("voice", "walle"):
            raise ApiError("mode 只能是 voice 或 walle")
        return await runtime.start_session(mode, str(payload.get("fx", "eve_cute")))

    @app.post("/api/session/stop", dependencies=guard)
    async def stop() -> dict[str, Any]:
        return await runtime.stop_session()

    @app.post("/api/panic", dependencies=guard)
    async def panic() -> dict[str, Any]:
        return await runtime.panic()

    @app.get("/api/catalog/settings", dependencies=guard)
    async def settings() -> dict[str, Any]:
        return catalog.settings_catalog()

    @app.patch("/api/settings", dependencies=guard)
    async def patch_settings(payload: Payload) -> dict[str, Any]:
        values = payload.get("values") or {}
        if not isinstance(values, dict):
            raise ApiError("values 必须是对象")
        try:
            result = catalog.apply_values(values)
        except catalog.CatalogError as exc:
            raise ApiError(str(exc)) from exc
        if payload.get("persist", True):
            result["written"] = patch({k: v for k, v in values.items()
                                      if k not in catalog.SECRET_ENVS})
        if payload.get("restart") and result["needsRestart"]:
            session = runtime.session
            mode = (session.mode if session is not None else None) or "voice"
            await runtime.stop_session(home=False)
            await runtime.start_session(mode)
            result["restarted"] = True
        return result

    @app.get("/api/catalog/library", dependencies=guard)
    async def library() -> dict[str, Any]:
        return catalog.library_catalog()

    @app.post("/api/actions/play", dependencies=guard)
    async def play(payload: Payload) -> dict[str, Any]:
        kind, name = str(payload.get("kind", "")), str(payload.get("name", ""))
        if kind in ("emotion", "dance"):
            validate_move(kind, name)
        if runtime.session is None:
            raise ApiError("尚未连接会话", "not_connected", 409)
        ok = await runtime.session.play(kind, name, replace=bool(payload.get("replace", True)))
        return {"ok": ok, "kind": kind, "name": name}

    @app.post("/api/actions/say", dependencies=guard)
    async def say(payload: Payload) -> dict[str, Any]:
        text = str(payload.get("text", ""))[:600]
        if runtime.session is None:
            raise ApiError("尚未连接会话", "not_connected", 409)
        return {"ok": await runtime.session.say(text)}

    @app.post("/api/actions/fx", dependencies=guard)
    async def fx(payload: Payload) -> dict[str, Any]:
        if runtime.session is None:
            raise ApiError("尚未连接会话", "not_connected", 409)
        if preset := payload.get("preset"):
            return {"ok": runtime.session.set_fx(str(preset))}
        params = payload.get("params") or {}
        return {"ok": runtime.session.set_fx_params(params), "params": runtime.session.fx_params()}

    @app.post("/api/actions/music", dependencies=guard)
    async def music(payload: Payload) -> dict[str, Any]:
        if runtime.session is None:
            raise ApiError("尚未连接会话", "not_connected", 409)
        return runtime.session.music(bool(payload.get("enabled", False)), payload.get("preset"))

    @app.post("/api/actions/pose", dependencies=guard)
    async def pose(payload: Payload) -> dict[str, Any]:
        if runtime.mini is None:
            raise ApiError("尚未连接真机", "not_connected", 409)
        if runtime.session is not None and runtime.session.active:
            raise ApiError("会话运行中不允许手动姿态，请先停止互动", "busy", 409)
        sanitize_pose(payload)  # 先校验，越界值直接拒绝
        return {"ok": True, "pose": await apply_pose(runtime.mini, payload)}

    @app.get("/api/devices", dependencies=guard)
    async def devices() -> dict[str, Any]:
        return runtime.devices()

    @app.post("/api/vision/snapshot", dependencies=guard)
    async def snapshot() -> dict[str, Any]:
        from config import config

        try:
            from app.frame_grab import grab

            jpeg = await asyncio.to_thread(grab, config.camera_keywords, config.camera_index)
        except Exception as exc:  # 相机不可用要如实告知
            raise ApiError(f"抓拍失败：{exc}", "camera", 503) from exc
        return {"jpeg": base64.b64encode(jpeg).decode(), "bytes": len(jpeg)}

    @app.get("/api/logs", dependencies=guard)
    async def logs(since: int = 0, limit: int = 400) -> dict[str, Any]:
        return {"events": bus.since(since, limit), "last": bus.last_seq}

    @app.get("/api/labs", dependencies=guard)
    async def lab_list() -> dict[str, Any]:
        return {"labs": labs.catalog(runtime.offline)}

    @app.post("/api/labs/{lab_id}/run", dependencies=guard)
    async def lab_run(lab_id: str, payload: Payload | None = None) -> dict[str, Any]:
        payload = payload or {}
        try:
            return await labs.run(lab_id, payload, runtime.offline)
        except ValueError as exc:
            raise ApiError(str(exc)) from exc

    @app.post("/api/labs/{lab_id}/cancel", dependencies=guard)
    async def lab_cancel(lab_id: str) -> dict[str, Any]:
        return {"cancelled": await labs.cancel(lab_id)}

    @app.post("/api/offline", dependencies=guard)
    async def offline(payload: Payload) -> dict[str, Any]:
        return runtime.set_offline(bool(payload.get("enabled", False)))

    @app.post("/api/shutdown", dependencies=guard)
    async def shutdown() -> dict[str, Any]:
        await labs.stop_all()
        await runtime.shutdown()
        return {"ok": True}

    @app.websocket("/api/events")
    async def events(ws: WebSocket, token: str = "") -> None:
        if token != TOKEN:
            await ws.close(code=4401)
            return
        await ws.accept()
        queue = bus.subscribe()
        try:
            for event in bus.since(0):
                await ws.send_text(json.dumps(event, ensure_ascii=False))
            while True:
                event = await queue.get()
                await ws.send_text(json.dumps(event, ensure_ascii=False))
        except WebSocketDisconnect:
            pass
        except RuntimeError:
            pass
        finally:
            bus.unsubscribe(queue)

    return app


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reachy Console bridge")
    parser.add_argument("--handshake", default="", help="握手文件路径（写端口与令牌）")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--serial", default=os.environ.get("REACHY_SERIAL", "auto"))
    parser.add_argument("--fake-mini", action="store_true", help="无硬件替身（冒烟/联调）")
    parser.add_argument("--no-connect", action="store_true", help="启动时不自动连接")
    args = parser.parse_args(argv)

    import uvicorn

    port = args.port or _free_port()
    app = create_app(fake=args.fake_mini, serial=args.serial,
                     auto_connect=not args.no_connect)
    sys.stdout = StdoutTee(app.state.bus)
    if args.handshake:
        path = Path(args.handshake)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"port": port, "token": TOKEN, "pid": os.getpid(),
                                    "version": VERSION, "fake": args.fake_mini}),
                        encoding="utf-8")
        os.chmod(path, 0o600)
    print(f"[BRIDGE] 127.0.0.1:{port} ready（fake={args.fake_mini}）", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
