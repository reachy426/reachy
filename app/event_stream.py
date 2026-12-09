"""WebSocket replay with an explicit gap marker and independent disconnect detection."""

import asyncio
import time

from anyio import create_task_group
from fastapi import WebSocket, WebSocketDisconnect

from app.events import EventBus


async def _send_history(ws: WebSocket, bus: EventBus, cursor: int) -> int:
    oldest, latest, events = bus.replay_after(cursor)
    if cursor < oldest - 1 or cursor > latest:
        await ws.send_json({"seq": 0, "t": time.time(), "type": "socket",
                            "data": {"state": "gap", "oldest": oldest, "latest": latest}})
    for event in events:
        await ws.send_json({**event, "replay": True})
    return latest


async def _send_events(ws: WebSocket, bus: EventBus, queue: asyncio.Queue, cursor: int) -> None:
    cursor = await _send_history(ws, bus, cursor)
    while True:
        event = await queue.get()
        if event["seq"] > cursor + 1:
            # The per-client queue can overflow even while the shared history can still fill the gap.
            cursor = await _send_history(ws, bus, cursor)
        if event["seq"] > cursor:
            await ws.send_json(event)
            cursor = event["seq"]


async def stream_events(ws: WebSocket, bus: EventBus, since: int) -> None:
    await ws.accept()
    queue = bus.subscribe()
    try:
        async with create_task_group() as group:
            async def send() -> None:
                try:
                    await _send_events(ws, bus, queue, since)
                except (WebSocketDisconnect, RuntimeError, OSError):
                    pass  # An in-flight send can see a closing transport first.
                finally:
                    group.cancel_scope.cancel()

            group.start_soon(send)
            while (await ws.receive())["type"] != "websocket.disconnect":
                pass
            group.cancel_scope.cancel()
    finally:
        bus.unsubscribe(queue)
