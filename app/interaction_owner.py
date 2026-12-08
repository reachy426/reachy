"""One owner of real robot motion/audio per macOS account, shared by CLI and bridge."""

import fcntl
from contextlib import contextmanager
from pathlib import Path


class InteractionBusy(RuntimeError):
    pass


@contextmanager
def interaction_owner(path: Path | None = None):
    path = path if path is not None else Path.home() / ".reachy-mini/interaction.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise InteractionBusy("Reachy 互动已运行，请先退出另一个控制台或 main.py") from exc
        yield
