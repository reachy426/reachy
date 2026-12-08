"""app/bridge.py — 本地控制台后端：FastAPI + WebSocket 事件流。

启动：`python -u -m app.bridge --handshake /tmp/handshake.json [--fake-mini]`。
只绑 127.0.0.1，端口随机，令牌写 0600 握手文件；Swift App 读文件后带 Bearer 连接。
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import secrets
import socket
import sys
import threading
import time
from collections.abc import AsyncGenerator
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from app.agent_api import register_agents
from app.agents import AgentRunner
from app.api import register
from app.events import EventBus, StdoutTee
from app.interaction_owner import InteractionBusy, interaction_owner
from app.labs import LabRunner
from app.state import VERSION, BridgeRuntime

TOKEN = secrets.token_urlsafe(24)


def create_app(*, fake: bool = False, serial: str = "auto",
               auto_connect: bool = True) -> FastAPI:
    bus = EventBus()
    agents = AgentRunner(fake=fake)
    runtime = BridgeRuntime(bus, serial=serial, fake=fake, agents=agents)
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
            await runtime.shutdown()

    app = FastAPI(title="Reachy Console Bridge", version=VERSION, lifespan=lifespan)
    app.state.bus, app.state.runtime, app.state.labs = bus, runtime, labs

    register(app, runtime, labs, bus, token=TOKEN, fake=fake)
    register_agents(app, agents, TOKEN)

    @app.websocket("/api/events")
    async def events(ws: WebSocket, token: str = "") -> None:
        if token != TOKEN:
            await ws.close(code=4401)
            return
        await ws.accept()
        queue = bus.subscribe()
        try:
            replay = bus.since(0)
            for event in replay:
                await ws.send_json({**event, "replay": True})
            last = replay[-1]["seq"] if replay else 0
            while True:
                event = await queue.get()
                if event["seq"] > last:
                    await ws.send_json(event)
                    last = event["seq"]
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
    parser.add_argument("--watch-stdin", action="store_true", help="stdin EOF 时退出（App 所有）")
    parser.add_argument("--reclaim", action="store_true", help="显式清理遗留进程；默认不清理")
    args = parser.parse_args(argv)
    owner = contextlib.nullcontext() if args.fake_mini else interaction_owner()
    try:
        with owner:
            if args.reclaim and not args.fake_mini:
                from app.reclaim import sweep

                sweep()
            return _serve(args)
    except InteractionBusy as exc:
        print(exc, file=sys.stderr, flush=True)
        return 2


def _watch_parent(server) -> None:
    """父进程退出后（被 launchd 收养成 ppid=1）自行收摊。

    之前每次 Console 被杀都会留下一个已加载 TTS/STT 的孤儿 bridge，
    实测单个 footprint 能到 15–29 GB，几台叠起来就把 24 GB 机器压进 50 GB swap。
    """
    parent = os.getppid()

    def run() -> None:
        while not server.should_exit:
            time.sleep(3.0)
            if os.getppid() != parent:
                print("[BRIDGE] 父进程已退出，bridge 自行关闭", flush=True)
                server.should_exit = True
                return

    threading.Thread(target=run, name="bridge-parent-watch", daemon=True).start()


def _serve(args: argparse.Namespace) -> int:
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
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    _watch_parent(server)
    if args.watch_stdin:
        def quit_on_eof() -> None:
            sys.stdin.buffer.read()
            server.should_exit = True

        threading.Thread(target=quit_on_eof, daemon=True).start()
    server.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
