"""Authenticated controls for typed turns and Reachy speaker mute."""

from typing import Annotated

from fastapi import Body
from pydantic import StrictBool

from app.actions import ActionError


def register(app, runtime, guard) -> None:
    @app.post("/api/actions/chat", dependencies=guard)
    async def chat(text: Annotated[str, Body(embed=True, max_length=600)]) -> dict[str, bool]:
        if not (text := text.strip()):
            raise ActionError("文字输入不能为空")
        return {"ok": runtime.session is not None and runtime.session.submit_text(text)}

    @app.post("/api/actions/mute", dependencies=guard)
    async def mute(muted: Annotated[StrictBool, Body(embed=True)]) -> dict[str, bool]:
        runtime._require_startup()
        runtime.get_session().set_muted(muted)
        return {"ok": True}
