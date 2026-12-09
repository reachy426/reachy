"""Own pending GUI session startup, surface errors, and prevent double audio opens."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import TYPE_CHECKING

from app.live_settings import LiveConfigurationError
from brain.music import music
from brain.tts import TTSConfigurationError

if TYPE_CHECKING:
    from app.session import RobotSession


class SessionStartError(RuntimeError):
    def __init__(self, message: str, code: str, status: int) -> None:
        super().__init__(message)
        self.message, self.code, self.status = message, code, status


class SessionLaunch:
    def __init__(self, report_error: Callable[[str], None], blocked: Callable[[], bool] = lambda: False) -> None:
        self._task: asyncio.Task | None = None
        self._plan: tuple[str, str] | None = None
        self._report_error, self._blocked = report_error, blocked

    @property
    def pending(self) -> bool:
        return self._task is not None and not self._task.done()

    @property
    def plan(self) -> tuple[str, str] | None:
        return self._plan if self.pending else None

    def require_idle(self) -> None:
        if self.pending:
            raise SessionStartError("互动正在启动，请等就绪或先停止", "session_starting", 409)

    def start(self, session: RobotSession, mode: str, fx: str, reload: tuple[str, ...] = (),
              *, defer_preflight: bool = False) -> None:
        self.require_idle()
        if not defer_preflight:
            try:
                session.preflight(mode)
            except TTSConfigurationError as exc:
                raise SessionStartError(str(exc), "tts_configuration", 400) from exc
            except LiveConfigurationError as exc:
                raise SessionStartError(str(exc), "live_configuration", 400) from exc
        self._plan = mode, fx
        self._task = asyncio.create_task(self._run(session, mode, fx, reload))

    async def _run(self, session: RobotSession, mode: str, fx: str, reload: tuple[str, ...]) -> None:
        if self._blocked():
            return
        try:
            await session.start(mode=mode, fx=fx, reload=reload)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — forward async initialization errors to the UI
            while isinstance(exc, ExceptionGroup):
                exc = exc.exceptions[0]
            configuration_error = isinstance(exc, (TTSConfigurationError, LiveConfigurationError))
            message = str(exc) if configuration_error else f"{type(exc).__name__}: {exc}"
            # Preflight can reject a reconfiguration without touching the current mode.
            if configuration_error and session.active:
                self._report_error(message)
                return
            keep_music = music.enabled and mode != "music"
            if keep_music:
                self._plan = "music", "none"
            try:
                await session.stop()
                if keep_music and not self._blocked():
                    session.music(True)
                    try:
                        await session.start(mode="music", fx="none")
                    except Exception:
                        await session.stop()
                        raise
            except Exception as cleanup:  # noqa: BLE001
                message += f"（后续处理失败：{cleanup}）"
            self._report_error(message)

    def cancel(self) -> None:
        if (task := self._task) is not None and not task.done() and not task.cancelling():
            task.cancel()

    async def cancel_pending(self) -> None:
        if (task := self._task) is not None and not task.done():
            self.cancel()
            await asyncio.gather(task, return_exceptions=True)
