from __future__ import annotations

import asyncio
import base64
import os
import sys
from pathlib import Path
from typing import Annotated, Any

from fastapi import Body, Depends, Header, HTTPException
from fastapi.responses import JSONResponse

from app import catalog, monitor, versions
from app.actions import ActionError, apply_pose, sanitize_pose, validate_move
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
        session = runtime.session
        if session is not None and "REACHY_OUTPUT_VOLUME" in values:
            session.update_output_volume()
        if runtime.agents is not None and not runtime.agents.enabled():
            await runtime.agents.cancel()
        if payload.get("restart") and result["needsRestart"] and session is not None and session.active:
            await runtime.start_session(session.mode or "voice", session.snapshot()["fx"] or "none",
                                        tuple(result["needsRestart"]))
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
        if (session := runtime.session) is None:
            raise ApiError("尚未连接会话", "not_connected", 409)
        enabled = bool(payload.get("enabled", False))
        if enabled and not session.active and session.mode != "music":
            await runtime.start_session("music", "none")
        result = session.music(enabled, payload.get("preset"))
        if not enabled and session.mode == "music":
            await runtime.stop_session()
        return result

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
        return await runtime.set_offline(bool(payload.get("enabled", False)))

    @app.post("/api/shutdown", dependencies=guard)
    async def shutdown() -> dict[str, Any]:
        await labs.stop_all()
        await runtime.shutdown()
        return {"ok": True}


