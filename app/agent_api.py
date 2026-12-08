"""Loopback, token-gated endpoints for proposals and explicit confirmation."""

from typing import Annotated

from fastapi import Body, Depends, Header, HTTPException

Payload = Annotated[dict, Body()]


def register_agents(app, runner, token: str) -> None:
    def auth(authorization: str = Header(default="")) -> None:
        if authorization != f"Bearer {token}":
            raise HTTPException(401, "bad token")

    @app.get("/api/agents", dependencies=[Depends(auth)])
    async def status():
        return runner.snapshot()

    @app.post("/api/agents/propose", dependencies=[Depends(auth)])
    async def propose(body: Payload):
        try:
            runner.offer(str(body.get("provider", "")), str(body.get("prompt", "")))
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return runner.snapshot()

    @app.post("/api/agents/approve", dependencies=[Depends(auth)])
    async def approve(body: Payload):
        try:
            runner.approve(str(body.get("id", "")))
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return runner.snapshot()

    @app.post("/api/agents/cancel", dependencies=[Depends(auth)])
    async def cancel():
        await runner.cancel()
        return runner.snapshot()
