"""Apply audio and offline changes without reopening a paid session."""

import asyncio
import os

from app.finish_task import finish
from app.live_settings import selected_voice_backend
from brain.music import music


def _local_plan(plan):
    if plan is not None and plan[0] == "voice" and selected_voice_backend() != "local":
        return None  # Only an explicit Start may open Live.
    return plan


def _resume(runtime, session, plan) -> None:
    if runtime.startup_blocked():
        return
    if runtime.audio_available and (plan := _local_plan(plan)) is not None:
        runtime._session_launch.start(session, *plan, defer_preflight=True)
    elif music.enabled:
        runtime._session_launch.start(session, "music", "none", defer_preflight=True)


def request_stop(runtime) -> None:
    runtime._session_launch.cancel()
    if runtime.session is not None:
        runtime.session.request_stop()


async def update(runtime, available: bool) -> dict[str, bool]:
    runtime._require_startup()
    runtime.audio_available = available
    session = runtime.get_session()
    launch = runtime._session_launch
    if (launch.plan is None and session.mode == "voice" and session.voice_backend == "local"
            and runtime.desired is not None and runtime.desired[0] == "voice" and session.duplex is not None):
        runtime.desired = "voice", session.snapshot()["fx"] or "none"
    await launch.cancel_pending()
    await session.reset_audio()
    session._factory["no_duplex"] = not available
    _resume(runtime, session, runtime.desired)
    return {"available": available}


async def set_music(runtime, enabled: bool, preset: str | None) -> dict:
    runtime._require_startup()
    session, launch = runtime.get_session(), runtime._session_launch
    target = launch.plan[0] if launch.plan is not None else session.mode
    if not enabled and target == "music":
        launch.cancel()
        await finish(runtime._stop_session())
    elif enabled and (session.mode == "voice" and session.voice_backend == "qwen_live"
                      or target == "voice" and selected_voice_backend() == "qwen_live"):
        # Join the socket and the uplink before enabling standalone music.
        launch.cancel()
        await finish(runtime._stop_session())
        runtime._require_startup()
    result = session.music(enabled, preset)
    if enabled and not session.active and not launch.pending:
        launch.start(session, "music", "none")
    return result


async def _reroute(runtime, enabled: bool) -> None:
    if (session := runtime.session) is None:
        return
    launch = runtime._session_launch
    mode = session.mode
    plan = launch.plan or ((mode, session.snapshot()["fx"] or "none") if mode else None)
    live = mode == "voice" and session.voice_backend == "qwen_live"
    voice_pending = launch.plan is not None and launch.plan[0] == "voice"
    if live and not enabled:
        return
    if mode == "voice" or voice_pending:
        await launch.cancel_pending()
        if live:
            await session.reset_audio()
        await session.discard_chat()
        _resume(runtime, session, plan)
    elif session.llm is not None:
        await session.discard_chat()


async def set_offline(runtime, enabled: bool) -> None:
    if runtime.offline == enabled:
        return
    runtime.offline = enabled
    os.environ["REACHY_OFFLINE"] = "1" if enabled else "0"
    runtime.bus.emit("state", offline=enabled)
    operations = [_reroute(runtime, enabled)]
    if enabled and runtime.agents is not None:
        operations.append(runtime.agents.cancel())
    if enabled and runtime.labs is not None:
        operations.append(runtime.labs.stop_network())
    await _settle(operations)


async def shutdown_sessions(runtime) -> None:
    operations = [runtime._stop_session()]
    if runtime.agents is not None:
        operations.append(runtime.agents.cancel())
    if runtime.labs is not None:
        operations.append(runtime.labs.stop_all())
    await _settle(operations)


async def _settle(operations) -> None:
    errors = [result for result in await asyncio.gather(*operations, return_exceptions=True)
              if isinstance(result, BaseException)]
    if errors:
        raise BaseExceptionGroup("资源清理失败", errors)
