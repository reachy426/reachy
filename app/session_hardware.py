"""Connect and drop robot motion independently of the GUI audio session."""

import asyncio

from app import fake
from app.daemon_supervisor import DaemonError

_CONNECTING = ("daemon_probe", "daemon_start", "daemon_ready", "sdk_connect")


async def connect(runtime) -> None:
    if runtime.startup_blocked() or (runtime.fake and runtime.mini is not None):
        return
    try:
        if runtime.mini is None:
            runtime.set_stage("daemon_probe", host=runtime.host, port=runtime.port)
        info = None if runtime.fake else await asyncio.to_thread(runtime.daemon.status)
        if runtime.startup_blocked():
            return
        if (mini := runtime.mini) is not None:
            if info is not None and not runtime._motion_failed and await asyncio.to_thread(mini.client.is_connected):
                return
            if runtime.startup_blocked():
                return
            runtime.set_stage("daemon_probe", host=runtime.host, port=runtime.port)
            await disconnect(runtime)
            if runtime.startup_blocked():
                return
        if runtime.fake:
            runtime.set_stage("daemon_ready", fake=True)
            mini = fake.FakeMini()
        else:
            if info is None:
                runtime.set_stage("daemon_start", serial=runtime.serial)
                info = await runtime.daemon.ensure()
            if runtime.startup_blocked():
                return
            runtime.set_stage("daemon_ready", serial=info.get("serial") or runtime.serial)
            runtime.set_stage("sdk_connect")
            mini = await asyncio.to_thread(runtime._connect_sdk)
        if mini is None:
            return
        runtime.mini = mini
        if runtime.startup_blocked():
            # The SDK may have finished enabling the motors while panic was waiting.
            try:
                await home(runtime)
            finally:
                await disconnect(runtime)
            return
        runtime.hardware_error = ""
        runtime.set_stage("motors_enabled")
        runtime.set_stage("neutral_pose")
        runtime.get_session().set_mini(mini)
        runtime.set_stage("connected", fake=runtime.fake)
    except Exception as exc:  # noqa: BLE001 — report hardware failure without stopping audio
        if not runtime.startup_blocked():
            message = str(exc) if isinstance(exc, DaemonError) else f"{type(exc).__name__}: {exc}"
            runtime.hardware_error = message
            runtime.set_stage("hardware_error", detail=message)
    finally:
        if runtime.startup_blocked() and not runtime.closing and runtime.stage in _CONNECTING:
            runtime.set_stage("connected" if runtime.mini is not None else "init", fake=runtime.fake)


async def disconnect(runtime) -> None:
    mini, runtime.mini = runtime.mini, None
    runtime._motion_failed = False
    if runtime.session is not None:
        runtime.session.set_mini(None)
    if getattr(mini, "client", None) is not None:
        from robot.connection import disconnect_mini

        await asyncio.to_thread(disconnect_mini, mini)


async def home(runtime) -> None:
    if runtime.mini is not None and not runtime._motion_failed:
        from app.session_control import home_mini

        await home_mini(runtime.mini)
        if not runtime.closing:
            runtime.bus.emit("stage", stage="homed")


async def close(runtime) -> None:
    try:
        await home(runtime)
    finally:
        try:
            await disconnect(runtime)
            runtime.session = None
        finally:
            try:
                await asyncio.to_thread(runtime.daemon.shutdown)
            finally:
                runtime.set_stage("closed")


async def check(runtime) -> None:
    from app.finish_task import finish

    if runtime.closing or runtime.mini is None or runtime.fake or runtime._hardware.locked():
        return
    async with runtime._hardware:
        await finish(_check_locked(runtime))


async def _check_locked(runtime) -> None:
    try:
        if runtime._motion_failed or not await asyncio.to_thread(runtime.mini.client.is_connected):
            runtime.hardware_error = runtime.hardware_error or "机器人已断开；Mac 互动仍可使用。"
            runtime.set_stage("hardware_error", detail=runtime.hardware_error)
            await disconnect(runtime)
    except Exception as exc:  # noqa: BLE001 — SDK errors must not stop audio
        runtime.motion_lost(runtime.mini, exc)
