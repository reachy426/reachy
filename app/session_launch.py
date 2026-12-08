"""Own pending GUI session startup, surface errors, and prevent double audio opens."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import TYPE_CHECKING

from brain.tts import TTSConfigurationError

if TYPE_CHECKING:
    from app.session import RobotSession


class SessionStartError(RuntimeError):
    def __init__(self, message: str, code: str, status: int) -> None:
        super().__init__(message)
        self.message, self.code, self.status = message, code, status


class SessionLaunch:
    def __init__(self, report_error: Callable[[str], None]) -> None:
        self._task: asyncio.Task | None = None
        self._report_error = report_error

    @property
    def pending(self) -> bool:
        return self._task is not None and not self._task.done()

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
        self._task = asyncio.create_task(self._run(session, mode, fx, reload))

    async def _run(self, session: RobotSession, mode: str, fx: str, reload: tuple[str, ...]) -> None:
        try:
            await session.start(mode=mode, fx=fx, reload=reload)
        except asyncio.CancelledError:
            raise
        except TTSConfigurationError as exc:
            # RobotSession preflights before stopping the current interaction.
            self._report_error(str(exc))
        except Exception as exc:  # noqa: BLE001 — forward async initialization errors to the UI
            try:
                await session.stop()
            except Exception as cleanup:  # noqa: BLE001
                self._report_error(f"{type(exc).__name__}: {exc}（清理失败：{cleanup}）")
            else:
                self._report_error(f"{type(exc).__name__}: {exc}")

    async def cancel_pending(self) -> None:
        task = self._task
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
