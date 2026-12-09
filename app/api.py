from __future__ import annotations

import asyncio
import base64
import os
import sys
from pathlib import Path
from typing import Annotated, Any

from fastapi import Body, Depends, Header, HTTPException
from fastapi.responses import JSONResponse

from app import api_dialogue, catalog, monitor, versions
from app.actions import ActionError, validate_move
from app.session_launch import SessionStartError
from app.settings_store import patch
from app.state import VERSION

Payload = Annotated[dict[str, Any], Body()]


class ApiError(Exception):
    def __init__(self, message: str, code: str = "bad_request", status: int = 400) -> None:
        super().__init__(message)
        self.message, self.code, self.status = message, code, status


def register(app, runtime, labs, bus, *, token: str, fake: bool) -> None:
    """把命令与查询挂到 FastAPI 实例上；token 由调用方生成。"""

    def auth(authorization: str = Header(default="")) -> None:
        if authorization.removeprefix("Bearer ").strip() != token:
            raise HTTPException(status_code=401, detail="bad token")

    guard = [Depends(auth)]
    api_dialogue.register(app, runtime, guard)
    app.add_api_route("/api/monitor", monitor.sample, methods=["GET"], dependencies=guard)
    @app.exception_handler(ApiError)
    @app.exception_handler(SessionStartError)
    async def _api_error(_request, exc: ApiError) -> JSONResponse:
        return JSONResponse(status_code=exc.status,
                            content={"code": exc.code, "message": exc.message})

    @app.exception_handler(ActionError)
    async def _action_error(_request, exc: ActionError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"code": "action", "message": str(exc)})

    @app.get("/api/health", dependencies=guard)
    async def health() -> dict[str, Any]:
        daemon = fake or await asyncio.to_thread(runtime.daemon.status) is not None
        return {"version": VERSION, "pid": os.getpid(), "fake": fake,
                "root": str(Path.cwd()), "python": sys.executable, "daemon": daemon}

    @app.get("/api/state", dependencies=guard)
    async def state() -> dict[str, Any]:
        return runtime.snapshot()

    @app.get("/api/versions", dependencies=guard)
    async def installed_versions() -> dict[str, Any]:
        return await versions.report(runtime)
    @app.post("/api/versions/check", dependencies=guard)
    async def check_versions() -> dict[str, Any]:
        return await versions.report(runtime, check=True)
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

    @app.post("/api/session/audio", dependencies=guard)
    async def audio(payload: Payload) -> dict[str, bool]:
        if not isinstance(available := payload.get("available"), bool):
            raise ApiError("available 必须是布尔值")
        return await runtime.update_audio(available)

    @app.post("/api/session/stop", dependencies=guard)
    async def stop() -> dict[str, Any]:
        return await runtime.stop_session()
    @app.post("/api/panic", dependencies=guard)
    async def panic() -> dict[str, Any]:
        await runtime.stop_session()
        return {"ok": True}
    @app.get("/api/catalog/settings", dependencies=guard)
    async def settings() -> dict[str, Any]:
        return catalog.settings_catalog()

    @app.patch("/api/settings", dependencies=guard)
    async def patch_settings(payload: Payload) -> dict[str, Any]:
        values = payload.get("values", {})
        persist, restart = payload.get("persist", True), payload.get("restart", False)
        if not isinstance(values, dict):
            raise ApiError("values 必须是对象")
        if not isinstance(persist, bool) or not isinstance(restart, bool):
            raise ApiError("persist 和 restart 必须是布尔值")
        try:
            result = catalog.apply_values(values, store=patch if persist else None,
                                          prepare_restart=runtime.prepare_settings_restart if restart else None)
        except catalog.CatalogError as exc:
            raise ApiError(str(exc)) from exc
        except OSError as exc:
            raise ApiError("无法写入或读取设置文件", "settings_write", 500) from exc
        if runtime.session is not None and "REACHY_OUTPUT_VOLUME" in result["applied"]:
            runtime.session.update_output_volume()
        if runtime.agents is not None and not runtime.agents.enabled():
            await runtime.agents.cancel()
        return result

    @app.get("/api/catalog/library", dependencies=guard)
    async def library() -> dict[str, Any]:
        return await asyncio.to_thread(catalog.library_catalog)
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
        return await runtime.set_music(bool(payload.get("enabled", False)), payload.get("preset"))

    @app.post("/api/actions/pose", dependencies=guard)
    async def pose(payload: Payload) -> dict[str, Any]:
        return {"ok": True, "pose": await runtime.set_pose(payload)}

    @app.get("/api/devices", dependencies=guard)
    async def devices() -> dict[str, Any]:
        return await asyncio.to_thread(monitor.devices, runtime)
    @app.post("/api/vision/snapshot", dependencies=guard)
    async def snapshot() -> dict[str, Any]:
        if fake:
            raise ApiError("演示模式不打开真实相机", "camera", 503)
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
        rows = labs.catalog(runtime.offline)
        return {"labs": [{**row, "blocked": "演示模式不运行真实实验"} for row in rows] if fake else rows}

    @app.post("/api/labs/{lab_id}/run", dependencies=guard)
    async def lab_run(lab_id: str, payload: Payload | None = None) -> dict[str, Any]:
        if fake:
            raise ApiError("演示模式不运行真实实验", "demo")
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
        return await runtime.set_offline(bool(payload.get("enabled", False)))

    @app.post("/api/shutdown", dependencies=guard)
    async def shutdown() -> dict[str, Any]:
        await runtime.shutdown()
        return {"ok": True}


